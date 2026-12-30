import logging
import os
from typing import Any, Callable, Dict, Optional

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from backend.app.core.config import settings
from backend.app.models.agent_call import AgentCall

logger = logging.getLogger("leadvoix.reservation_recovery")

_TWILIO_STATUS_MAP = {
    "queued": "queued",
    "initiated": "initiated",
    "ringing": "ringing",
    "in-progress": "in-progress",
    "answered": "in-progress",
    "completed": "completed",
    "failed": "failed",
    "busy": "busy",
    "no-answer": "no-answer",
    "canceled": "canceled",
}


def _parse_duration(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, int) and raw >= 0:
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    return None


def _get_twilio_client(client: Optional[Client] = None) -> Optional[Client]:
    if client is not None:
        return client
    account_sid = (getattr(settings, "TWILIO_ACCOUNT_SID", None) or "").strip()
    auth_token = (getattr(settings, "TWILIO_AUTH_TOKEN", None) or "").strip()
    if not account_sid or not auth_token:
        return None
    return Client(account_sid, auth_token)


def lookup_twilio_call_for_reconciliation(
    agent_call: AgentCall,
    *,
    client: Optional[Client] = None,
) -> Dict[str, Any]:
    """Queries Twilio REST API for an authoritative call state.

    - Known `provider_call_id` (Twilio Call SID): fetches directly via `calls(sid).fetch()`.
    - Missing `provider_call_id`: NEVER guesses by phone number + approximate timestamp.
      Returns `indeterminate` and logs a structured warning for manual reconciliation.
    - Timeouts, rate limits, 5xx, and network errors return `indeterminate` so the
      reservation is never prematurely released.
    """
    call_sid = (getattr(agent_call, "provider_call_id", None) or "").strip()
    if not call_sid:
        logger.warning(
            "Manual reconciliation required: stale call missing provider_call_id "
            "[call_id=%s, organization_id=%s, correlation_id=%s]",
            getattr(agent_call, "id", None),
            getattr(agent_call, "organization_id", None),
            getattr(agent_call, "correlation_id", None),
        )
        return {
            "status": "indeterminate",
            "reason": "missing_provider_call_id",
            "manual_reconciliation_required": True,
        }

    twilio_client = _get_twilio_client(client)
    if twilio_client is None:
        logger.warning(
            "Twilio credentials unavailable for reservation reconciliation [call_id=%s]",
            getattr(agent_call, "id", None),
        )
        return {
            "status": "indeterminate",
            "reason": "twilio_not_configured",
        }

    try:
        fetched = twilio_client.calls(call_sid).fetch()
    except TwilioRestException as exc:
        if getattr(exc, "status", None) == 404:
            logger.info(
                "Twilio confirmed call SID not found [call_id=%s, sid=%s]",
                getattr(agent_call, "id", None),
                call_sid,
            )
            return {"status": "not_found"}
        logger.warning(
            "Twilio REST error during reconciliation [call_id=%s, sid=%s, http_status=%s]",
            getattr(agent_call, "id", None),
            call_sid,
            getattr(exc, "status", None),
        )
        return {
            "status": "indeterminate",
            "reason": f"twilio_http_{getattr(exc, 'status', 'error')}",
        }
    except Exception as exc:
        logger.warning(
            "Unexpected error during Twilio reconciliation [call_id=%s, sid=%s, error=%s]",
            getattr(agent_call, "id", None),
            call_sid,
            type(exc).__name__,
        )
        return {
            "status": "indeterminate",
            "reason": type(exc).__name__,
        }

    raw_status = (getattr(fetched, "status", "") or "").strip().lower()
    normalized = _TWILIO_STATUS_MAP.get(raw_status)
    if not normalized:
        logger.warning(
            "Unknown Twilio status during reconciliation [call_id=%s, sid=%s, status=%s]",
            getattr(agent_call, "id", None),
            call_sid,
            raw_status,
        )
        return {
            "status": "indeterminate",
            "reason": f"unknown_status_{raw_status or 'empty'}",
        }

    return {
        "provider_call_id": getattr(fetched, "sid", None) or call_sid,
        "status": normalized,
        "duration": _parse_duration(getattr(fetched, "duration", None)),
    }


def build_twilio_lookup_adapter(
    *,
    client: Optional[Client] = None,
) -> Optional[Callable[[AgentCall], Dict[str, Any]]]:
    """Returns a Twilio reconciliation lookup callback when live Twilio is configured."""
    if client is not None:
        return lambda agent_call: lookup_twilio_call_for_reconciliation(
            agent_call,
            client=client,
        )
    voice_provider = os.getenv("VOICE_PROVIDER", "").strip().lower()
    if voice_provider == "mock":
        return None
    if _get_twilio_client() is None:
        return None
    return lambda agent_call: lookup_twilio_call_for_reconciliation(agent_call)
