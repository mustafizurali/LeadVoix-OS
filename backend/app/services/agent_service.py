from typing import Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.agent import Agent
from backend.app.schemas.agent import AgentCreate, AgentUpdate
from backend.app.utils.phone import normalize_phone


def _resolve_and_validate_twilio_number(
    db: Session,
    raw_number: Optional[str],
    exclude_agent_id: Optional[int] = None,
) -> Tuple[Optional[str], Optional[str]]:
    if raw_number is None or not str(raw_number).strip():
        return None, None

    cleaned = str(raw_number).strip()
    norm_num, ext = normalize_phone(cleaned)
    if not norm_num or not norm_num.startswith("+") or ext is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Twilio phone number. Use E.164 format (e.g. +14155551234).",
        )

    query = db.query(Agent).filter(Agent.twilio_phone_number_normalized == norm_num)
    if exclude_agent_id is not None:
        query = query.filter(Agent.id != exclude_agent_id)
    if query.first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Twilio phone number is already assigned to another agent.",
        )

    return norm_num, norm_num


def create_agent(
    db: Session,
    agent_data: AgentCreate,
    organization_id: int,
) -> Agent:
    raw_num, norm_num = _resolve_and_validate_twilio_number(
        db, agent_data.twilio_phone_number
    )
    agent = Agent(
        name=agent_data.name,
        description=agent_data.description,
        voice=agent_data.voice,
        language=agent_data.language,
        system_prompt=agent_data.system_prompt,
        greeting_message=agent_data.greeting_message,
        is_active=agent_data.is_active,
        twilio_phone_number=raw_num,
        twilio_phone_number_normalized=norm_num,
        organization_id=organization_id,
    )

    try:
        db.add(agent)
        db.commit()
        db.refresh(agent)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Twilio phone number is already assigned to another agent.",
        ) from exc

    return agent


def get_agents(
    db: Session,
    organization_id: int,
):
    return (
        db.query(Agent)
        .filter(
            Agent.organization_id == organization_id
        )
        .order_by(Agent.id.desc())
        .all()
    )


def get_agent_by_id(
    db: Session,
    agent_id: int,
    organization_id: int,
):
    return (
        db.query(Agent)
        .filter(
            Agent.id == agent_id,
            Agent.organization_id == organization_id,
        )
        .first()
    )


def update_agent(
    db: Session,
    agent: Agent,
    agent_data: AgentUpdate,
) -> Agent:
    update_data = agent_data.model_dump(
        exclude_unset=True
    )

    if "twilio_phone_number" in update_data:
        raw_num, norm_num = _resolve_and_validate_twilio_number(
            db,
            update_data.pop("twilio_phone_number"),
            exclude_agent_id=agent.id,
        )
        agent.twilio_phone_number = raw_num
        agent.twilio_phone_number_normalized = norm_num

    for field, value in update_data.items():
        setattr(agent, field, value)

    try:
        db.commit()
        db.refresh(agent)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Twilio phone number is already assigned to another agent.",
        ) from exc

    return agent


def delete_agent(
    db: Session,
    agent: Agent,
) -> None:
    db.delete(agent)
    db.commit()