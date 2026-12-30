import logging
import os
from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

logger = logging.getLogger(__name__)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.db.database import get_db
from backend.app.models.agent import Agent
from backend.app.models.agent_call import AgentCall
from backend.app.models.user import User
from backend.app.schemas.agent_call import (
    AgentCallCreate,
    AgentCallResponse,
    AgentCallUpdate,
)
from backend.app.services.agent_call import (
    create_agent_call,
    get_agent_calls,
    get_agent_call,
    update_agent_call,
    delete_agent_call,
)
from backend.app.api.voice import try_enqueue_call_processing_job
from backend.app.services.call_processing_worker import run_worker_cycle
from backend.app.services.voice_call import (
    initiate_voice_call,
    end_voice_call,
)
from backend.app.services.subscription import (
    release_call_reservation,
    reserve_call_quota,
)
from backend.app.utils.dependencies import get_current_user, get_current_org_admin_user
from backend.app.utils.phone import normalize_phone


router = APIRouter(
    prefix="/agents",
    tags=["Agent Calls"],
)


def get_authorized_agent(
    db: Session,
    agent_id: int,
    organization_id: int,
) -> Agent:
    agent = (
        db.query(Agent)
        .filter(
            Agent.id == agent_id,
            Agent.organization_id == organization_id,
        )
        .first()
    )

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )

    return agent


def get_authorized_call(
    db: Session,
    agent_id: int,
    call_id: int,
    organization_id: int,
):
    agent_call = (
        db.query(AgentCall)
        .filter(
            AgentCall.id == call_id,
            AgentCall.agent_id == agent_id,
            AgentCall.organization_id == organization_id,
        )
        .first()
    )

    if not agent_call:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent call not found",
        )

    return agent_call


@router.post(
    "/{agent_id}/calls",
    response_model=AgentCallResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_call(
    agent_id: int,
    call_data: AgentCallCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    agent = get_authorized_agent(
        db, agent_id, current_user.organization_id
    )

    return create_agent_call(
        db,
        agent_id,
        agent.organization_id,
        call_data,
    )


@router.post(
    "/{agent_id}/calls/{call_id}/initiate",
    response_model=AgentCallResponse,
)
def initiate_call(
    agent_id: int,
    call_id: int,
    to_number: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    agent = get_authorized_agent(
        db, agent_id, current_user.organization_id
    )

    agent_call = get_authorized_call(
        db,
        agent_id,
        call_id,
        current_user.organization_id,
    )

    if getattr(agent, "is_active", True) is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Agent is inactive. Activate the agent before initiating a call.",
        )

    if agent_call.provider_call_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This call has already been initiated",
        )

    norm_phone, ext = normalize_phone(to_number)
    if not norm_phone:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid destination phone number. Use E.164 format (e.g. +14155551234).",
        )

    if not agent_call.caller_phone and to_number:
        agent_call.caller_phone = to_number
        agent_call.caller_phone_normalized = norm_phone
        agent_call.caller_phone_extension = ext

    voice_provider = os.getenv("VOICE_PROVIDER", "").strip().lower()
    agent_number = (getattr(agent, "twilio_phone_number", None) or "").strip()
    from_number = agent_number or (settings.TWILIO_PHONE_NUMBER or "").strip()
    if voice_provider != "mock":
        account_sid = (getattr(settings, "TWILIO_ACCOUNT_SID", None) or "").strip()
        auth_token = (getattr(settings, "TWILIO_AUTH_TOKEN", None) or "").strip()
        if not account_sid or not auth_token:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Twilio credentials are not configured for this environment.",
            )
        if not from_number:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Outbound caller ID (TWILIO_PHONE_NUMBER) is not configured for this environment.",
            )

    # Persist normalized caller phone before Phase 1 reservation commit
    if not agent_call.caller_phone and to_number:
        agent_call.caller_phone = to_number
        agent_call.caller_phone_normalized = norm_phone
        agent_call.caller_phone_extension = ext
        db.flush()

    # Phase 1: lock organization, verify quota, reserve exact seconds, and COMMIT immediately
    # so no database row lock or transaction is held during the Twilio HTTPS call.
    reserved_seconds = reserve_call_quota(
        db,
        agent_call,
        current_user.organization_id,
    )

    # Phase 2 & 3: call provider without DB lock, passing exact reserved_seconds as time_limit.
    try:
        return initiate_voice_call(
            db=db,
            agent=agent,
            agent_call=agent_call,
            to_number=to_number,
            from_number=from_number,
            time_limit=reserved_seconds,
        )
    except RuntimeError as exc:
        release_call_reservation(db, agent_call, mark_failed=True)
        logger.error("Twilio call initiation failed for call_id=%s: %s", call_id, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Twilio Error: {str(exc)}",
        ) from exc
    except SQLAlchemyError as exc:
        release_call_reservation(db, agent_call, mark_failed=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save the call status",
        ) from exc
    except Exception:
        release_call_reservation(db, agent_call, mark_failed=True)
        raise


@router.post(
    "/{agent_id}/calls/{call_id}/end",
    response_model=AgentCallResponse,
)
def end_call(
    agent_id: int,
    call_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
):
    get_authorized_agent(
        db, agent_id, current_user.organization_id
    )

    agent_call = get_authorized_call(
        db,
        agent_id,
        call_id,
        current_user.organization_id,
    )

    if not agent_call.provider_call_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Call has not been initiated",
        )

    try:
        completed_call = end_voice_call(
            db=db,
            agent_call=agent_call,
        )
        if os.getenv("VOICE_PROVIDER", "").strip().lower() == "mock":
            enqueued = try_enqueue_call_processing_job(db, completed_call)
            if enqueued:
                db.commit()
                if background_tasks is not None:
                    background_tasks.add_task(
                        run_worker_cycle,
                        worker_id=f"mock-call-{completed_call.id}",
                    )
        return completed_call
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The voice provider could not end the call",
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save the call status",
        ) from exc


@router.get(
    "/{agent_id}/calls",
    response_model=List[AgentCallResponse],
)
def get_calls(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    get_authorized_agent(
        db, agent_id, current_user.organization_id
    )

    return get_agent_calls(db, agent_id)


@router.get(
    "/{agent_id}/calls/{call_id}",
    response_model=AgentCallResponse,
)
def get_call(
    agent_id: int,
    call_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_authorized_call(
        db,
        agent_id,
        call_id,
        current_user.organization_id,
    )


@router.put(
    "/{agent_id}/calls/{call_id}",
    response_model=AgentCallResponse,
)
def update_call(
    agent_id: int,
    call_id: int,
    call_data: AgentCallUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    agent_call = get_authorized_call(
        db,
        agent_id,
        call_id,
        current_user.organization_id,
    )

    return update_agent_call(
        db,
        agent_call,
        call_data,
    )


@router.delete(
    "/{agent_id}/calls/{call_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_call(
    agent_id: int,
    call_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_org_admin_user),
):
    agent_call = get_authorized_call(
        db,
        agent_id,
        call_id,
        current_user.organization_id,
    )

    delete_agent_call(db, agent_call)
