from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import os
from typing import Any, Dict, Optional
import uuid

from fastapi import HTTPException
import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.core.config import parse_internal_test_org_ids, settings
from backend.app.models.agent import Agent
from backend.app.models.agent_call import AgentCall
from backend.app.models.organization import Organization
from backend.app.models.subscription import Subscription

logger = logging.getLogger("leadvoix.subscription")


RAZORPAY_BASE_URL = "https://api.razorpay.com/v1"

PLAN_CONFIG: Dict[str, Dict[str, Any]] = {
    "free": {
        "name": "Free Trial",
        "price_usd": 0,
        "max_agents": 1,
        "max_minutes": 30,
    },
    "starter": {
        "name": "Starter",
        "price_usd": 129,
        "max_agents": 1,
        "max_minutes": 300,
    },
    "growth": {
        "name": "Professional",
        "price_usd": 299,
        "max_agents": 3,
        "max_minutes": 1000,
    },
    "scale": {
        "name": "Scale",
        "price_usd": 699,
        "max_agents": 10,
        "max_minutes": 2500,
    },
}


def get_razorpay_credentials():
    key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
    key_secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()

    if not key_id or not key_secret:
        raise ValueError("Razorpay credentials are not configured")

    return key_id, key_secret


def get_razorpay_plan_id(plan: str):
    plan_map = {
        "starter": os.getenv("RAZORPAY_STARTER_PLAN_ID", "").strip(),
        "growth": os.getenv("RAZORPAY_GROWTH_PLAN_ID", "").strip(),
        "scale": os.getenv("RAZORPAY_SCALE_PLAN_ID", "").strip(),
    }

    plan_id = plan_map.get(plan.lower().strip())

    if not plan_id:
        raise ValueError(f"Razorpay plan is not configured for: {plan}")

    return plan_id


def create_razorpay_subscription(
    plan: str,
    total_count: int = 12,
    customer_notify: bool = True,
):
    key_id, key_secret = get_razorpay_credentials()
    razorpay_plan_id = get_razorpay_plan_id(plan)

    payload = {
        "plan_id": razorpay_plan_id,
        "total_count": total_count,
        "customer_notify": 1 if customer_notify else 0,
    }

    response = httpx.post(
        f"{RAZORPAY_BASE_URL}/subscriptions",
        json=payload,
        auth=(key_id, key_secret),
        timeout=30.0,
    )

    response.raise_for_status()

    return response.json()


def cancel_razorpay_subscription(
    provider_subscription_id: str,
    cancel_at_cycle_end: bool = True,
) -> Dict[str, Any]:
    key_id, key_secret = get_razorpay_credentials()
    response = httpx.post(
        f"{RAZORPAY_BASE_URL}/subscriptions/{provider_subscription_id}/cancel",
        json={"cancel_at_cycle_end": 1 if cancel_at_cycle_end else 0},
        auth=(key_id, key_secret),
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()


def verify_razorpay_webhook_signature(raw_body: bytes, signature: str) -> bool:
    secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()
    if not secret or not signature:
        return False
    expected = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def verify_razorpay_payment_signature(
    razorpay_payment_id: str,
    razorpay_subscription_id: str,
    razorpay_signature: str,
) -> bool:
    secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    if not secret:
        raise ValueError("Razorpay credentials are not configured")
    if not razorpay_payment_id or not razorpay_subscription_id or not razorpay_signature:
        return False
    message = f"{razorpay_payment_id.strip()}|{razorpay_subscription_id.strip()}".encode("utf-8")
    expected = hmac.new(
        secret.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, razorpay_signature.strip())


def confirm_subscription_payment(
    db: Session,
    organization_id: int,
    razorpay_payment_id: str,
    razorpay_subscription_id: str,
    razorpay_signature: str,
) -> Dict[str, Any]:
    subscription = (
        db.query(Subscription)
        .filter(
            Subscription.organization_id == organization_id,
            Subscription.provider_subscription_id == razorpay_subscription_id.strip(),
        )
        .first()
    )
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")

    try:
        is_valid = verify_razorpay_payment_signature(
            razorpay_payment_id=razorpay_payment_id,
            razorpay_subscription_id=subscription.provider_subscription_id or "",
            razorpay_signature=razorpay_signature,
        )
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if not is_valid:
        raise HTTPException(status_code=403, detail="Invalid Razorpay payment signature")

    if subscription.status == "active":
        return {
            "status": "duplicate",
            "subscription": subscription,
            "detail": "Subscription payment already confirmed",
        }

    if subscription.status in ("cancelled", "expired", "halted"):
        raise HTTPException(
            status_code=409,
            detail=f"Subscription cannot be activated from '{subscription.status}' state",
        )

    subscription.status = "active"
    subscription.cancel_at_period_end = False
    _sync_org_plan(db, subscription.organization_id, subscription.plan)
    db.commit()
    db.refresh(subscription)

    return {
        "status": "verified",
        "subscription": subscription,
        "detail": "Subscription payment verified and activated",
    }


def _from_unix_ts(ts: Any) -> Optional[datetime]:
    if isinstance(ts, (int, float)) and ts > 0:
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    return None


def _sync_org_plan(db: Session, organization_id: int, plan: str) -> None:
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org:
        org.plan = plan


def _same_utc_dt(a: Optional[datetime], b: Optional[datetime]) -> bool:
    if a is None or b is None:
        return a is None and b is None
    a_utc = a if a.tzinfo else a.replace(tzinfo=timezone.utc)
    b_utc = b if b.tzinfo else b.replace(tzinfo=timezone.utc)
    return a_utc == b_utc


def process_razorpay_webhook_event(db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    event = (payload.get("event") or "").strip()
    event_payload = payload.get("payload") or {}
    sub_entity = (event_payload.get("subscription") or {}).get("entity") or {}
    pay_entity = (event_payload.get("payment") or {}).get("entity") or {}

    provider_sub_id = sub_entity.get("id") or pay_entity.get("subscription_id")
    if not provider_sub_id:
        return {"status": "ignored", "detail": "Missing subscription identifier"}

    subscription = (
        db.query(Subscription)
        .filter(Subscription.provider_subscription_id == provider_sub_id)
        .first()
    )
    if not subscription:
        return {"status": "ignored", "detail": "Subscription not found"}

    period_start = _from_unix_ts(sub_entity.get("current_start"))
    period_end = _from_unix_ts(sub_entity.get("current_end"))

    if event in ("subscription.authenticated", "subscription.activated", "subscription.resumed"):
        if (
            subscription.status == "active"
            and (period_start is None or _same_utc_dt(subscription.current_period_start, period_start))
            and (period_end is None or _same_utc_dt(subscription.current_period_end, period_end))
        ):
            return {"status": "duplicate", "subscription_id": subscription.id, "subscription_status": subscription.status}
        subscription.status = "active"
        subscription.cancel_at_period_end = False
        if period_start:
            subscription.current_period_start = period_start
        if period_end:
            subscription.current_period_end = period_end
        _sync_org_plan(db, subscription.organization_id, subscription.plan)

    elif event in ("subscription.charged", "payment.captured"):
        if (
            subscription.status == "active"
            and period_start is not None
            and _same_utc_dt(subscription.current_period_start, period_start)
            and _same_utc_dt(subscription.current_period_end, period_end)
        ):
            return {"status": "duplicate", "subscription_id": subscription.id, "subscription_status": subscription.status}
        subscription.status = "active"
        if period_start:
            subscription.current_period_start = period_start
        if period_end:
            subscription.current_period_end = period_end
        _sync_org_plan(db, subscription.organization_id, subscription.plan)

    elif event in ("subscription.pending", "subscription.halted", "payment.failed"):
        target_status = "halted" if event == "subscription.halted" else "past_due"
        if subscription.status == target_status:
            return {"status": "duplicate", "subscription_id": subscription.id, "subscription_status": subscription.status}
        subscription.status = target_status
        if target_status == "halted":
            _sync_org_plan(db, subscription.organization_id, "free")

    elif event in ("subscription.cancelled", "subscription.completed", "subscription.expired"):
        target_status = "expired" if event == "subscription.expired" else "cancelled"
        if subscription.status == target_status:
            return {"status": "duplicate", "subscription_id": subscription.id, "subscription_status": subscription.status}
        subscription.status = target_status
        subscription.cancel_at_period_end = False
        _sync_org_plan(db, subscription.organization_id, "free")

    else:
        return {"status": "ignored", "detail": f"Unhandled event '{event}'"}

    db.commit()
    db.refresh(subscription)
    return {
        "status": "processed",
        "event": event,
        "subscription_id": subscription.id,
        "subscription_status": subscription.status,
    }


FREE_TRIAL_DAYS = 7
BILLABLE_CALL_STATUSES = ("completed",)
RESERVED_CALL_STATUSES = ("initiating", "queued", "initiated", "ringing", "in-progress")
TERMINAL_CALL_STATUSES = ("completed", "failed", "busy", "no-answer", "canceled")
DEFAULT_OUTBOUND_RESERVATION_SECONDS = 60
RESERVATION_GRACE_SECONDS = 120
RECONCILIATION_CLAIM_LEASE_SECONDS = 120


def _normalize_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_free_trial_expired(
    organization: Optional[Organization],
    now_utc: Optional[datetime] = None,
    *,
    internal_test_org_ids: Optional[set[int] | frozenset[int]] = None,
) -> bool:
    """Evaluates whether a free-plan organization's 7-day trial has expired.

    - Valid `trial_ends_at`: expired iff `trial_ends_at <= now_utc`.
    - NULL `trial_ends_at`: fails closed (expired) UNLESS the organization ID is
      explicitly listed in `INTERNAL_TEST_ORG_IDS`.
    """
    trial_end = _normalize_utc(getattr(organization, "trial_ends_at", None))
    if trial_end is None:
        if organization is None:
            return True
        org_id = getattr(organization, "id", None)
        allowlist = (
            internal_test_org_ids
            if internal_test_org_ids is not None
            else parse_internal_test_org_ids(
                os.getenv("INTERNAL_TEST_ORG_IDS", settings.INTERNAL_TEST_ORG_IDS)
            )
        )
        return not (isinstance(org_id, int) and org_id in allowlist)
    now = now_utc or datetime.now(timezone.utc)
    return trial_end <= now


def lock_organization_for_quota(db: Session, organization_id: int) -> Optional[Organization]:
    """Acquires a row-level FOR UPDATE lock on the Organization on PostgreSQL.

    Fails loudly if the database bind/dialect cannot be determined so production
    PostgreSQL never silently proceeds without a row lock.
    """
    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    dialect = getattr(bind, "dialect", None)
    dialect_name = getattr(dialect, "name", None)
    if not dialect_name:
        raise RuntimeError(
            "Unable to determine database dialect for organization quota lock."
        )

    query = db.query(Organization).filter(Organization.id == organization_id)
    if dialect_name != "sqlite":
        query = query.with_for_update()
    return query.first()


def _is_period_expired(subscription: Subscription) -> bool:
    end = _normalize_utc(getattr(subscription, "current_period_end", None))
    if end is None:
        return False
    return end <= datetime.now(timezone.utc)


def get_effective_plan(db: Session, organization_id: int) -> tuple[str, Optional[Subscription]]:
    latest_sub = (
        db.query(Subscription)
        .filter(Subscription.organization_id == organization_id)
        .order_by(Subscription.created_at.desc(), Subscription.id.desc())
        .first()
    )
    if latest_sub:
        if latest_sub.status == "active" and not _is_period_expired(latest_sub):
            return (latest_sub.plan if latest_sub.plan in PLAN_CONFIG else "free"), latest_sub
        if latest_sub.status in ("past_due", "halted", "cancelled", "expired") or _is_period_expired(latest_sub):
            return "free", latest_sub

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org and org.plan in PLAN_CONFIG:
        return org.plan, latest_sub
    return "free", latest_sub


def get_organization_usage(db: Session, organization_id: int) -> Dict[str, Any]:
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    effective_plan, latest_sub = get_effective_plan(db, organization_id)
    limits = PLAN_CONFIG.get(effective_plan, PLAN_CONFIG["free"])
    max_minutes = int(limits["max_minutes"])
    max_seconds = max_minutes * 60

    agents_used = (
        db.query(Agent)
        .filter(Agent.organization_id == organization_id, Agent.is_active == True)
        .count()
    )

    now_utc = datetime.now(timezone.utc)
    has_active_paid_sub = bool(
        latest_sub
        and effective_plan != "free"
        and latest_sub.status == "active"
        and not _is_period_expired(latest_sub)
    )

    call_query = db.query(func.coalesce(func.sum(AgentCall.duration), 0)).filter(
        AgentCall.organization_id == organization_id,
        AgentCall.status.in_(BILLABLE_CALL_STATUSES),
        AgentCall.duration.isnot(None),
        AgentCall.duration > 0,
    )

    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None

    if has_active_paid_sub and latest_sub is not None:
        period_start = _normalize_utc(latest_sub.current_period_start) or now_utc.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        period_end = _normalize_utc(latest_sub.current_period_end)
        call_query = call_query.filter(AgentCall.created_at >= period_start)
        if period_end is not None:
            call_query = call_query.filter(AgentCall.created_at < period_end)

    raw_seconds = call_query.scalar()
    seconds_used = int(raw_seconds) if isinstance(raw_seconds, (int, float)) else 0

    active_calls = (
        db.query(AgentCall)
        .filter(
            AgentCall.organization_id == organization_id,
            AgentCall.status.in_(RESERVED_CALL_STATUSES),
        )
        .all()
    )
    reserved_seconds = 0
    for active_call in active_calls:
        stored_reserve = getattr(active_call, "reserved_seconds", None)
        hold = int(stored_reserve) if isinstance(stored_reserve, (int, float)) and stored_reserve > 0 else 0
        started_at = _normalize_utc(getattr(active_call, "started_at", None))
        elapsed = 0
        if started_at is not None:
            raw_elapsed = int((now_utc - started_at).total_seconds())
            if raw_elapsed > 0:
                elapsed = raw_elapsed
        reserved_seconds += max(hold, elapsed)

    total_consumed_seconds = seconds_used + reserved_seconds
    remaining_seconds = max(0, max_seconds - total_consumed_seconds)
    minutes_used = round(float(seconds_used) / 60.0, 1)

    is_paid_expired = bool(
        latest_sub and latest_sub.status == "active" and _is_period_expired(latest_sub)
    )
    is_trial_expired = bool(
        effective_plan == "free"
        and not has_active_paid_sub
        and is_free_trial_expired(org, now_utc)
    )

    return {
        "plan": effective_plan,
        "plan_details": limits,
        "agents_used": agents_used,
        "minutes_used": minutes_used,
        "seconds_used": seconds_used,
        "reserved_seconds": reserved_seconds,
        "in_flight_seconds": reserved_seconds,
        "max_seconds": max_seconds,
        "remaining_seconds": remaining_seconds,
        "period_start": period_start,
        "period_end": period_end,
        "trial_ends_at": _normalize_utc(getattr(org, "trial_ends_at", None)),
        "subscription": latest_sub,
        "is_expired": is_paid_expired,
        "is_trial_expired": is_trial_expired,
    }


def enforce_agent_limit(db: Session, organization_id: int) -> None:
    usage = get_organization_usage(db, organization_id)
    max_agents = usage["plan_details"]["max_agents"]
    if usage["agents_used"] >= max_agents:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Active AI agent limit reached ({usage['agents_used']}/{max_agents}) "
                f"for the {usage['plan']} plan. Upgrade your subscription to add more agents."
            ),
        )


def enforce_call_minute_limit(
    db: Session,
    organization_id: int,
    *,
    lock: bool = False,
) -> int:
    if lock:
        lock_organization_for_quota(db, organization_id)

    usage = get_organization_usage(db, organization_id)
    sub = usage["subscription"]
    if sub and sub.status in ("past_due", "halted"):
        raise HTTPException(
            status_code=403,
            detail="Subscription payment is past due or halted. Update billing to continue making calls.",
        )
    if usage["is_expired"]:
        raise HTTPException(
            status_code=403,
            detail="Your subscription period has expired. Please renew to continue making calls.",
        )
    if usage["is_trial_expired"]:
        raise HTTPException(
            status_code=403,
            detail="Your 7-day free trial has expired. Upgrade your subscription to continue making calls.",
        )

    max_seconds = usage["max_seconds"]
    total_consumed_seconds = usage["seconds_used"] + usage["reserved_seconds"]
    if total_consumed_seconds >= max_seconds:
        max_minutes = usage["plan_details"]["max_minutes"]
        period_label = "Lifetime trial" if usage["plan"] == "free" else "Monthly"
        raise HTTPException(
            status_code=403,
            detail=(
                f"{period_label} call minute limit reached ({usage['minutes_used']}/{max_minutes} min) "
                f"for the {usage['plan']} plan. Upgrade your subscription to continue."
            ),
        )

    return max(0, max_seconds - total_consumed_seconds)


def reserve_call_quota(
    db: Session,
    agent_call: AgentCall,
    organization_id: int,
    *,
    max_reserve_seconds: Optional[int] = None,
) -> int:
    """Phase 1 of outbound call initiation:

    1. Acquires FOR UPDATE row lock on Organization (PostgreSQL).
    2. Rejects duplicate/already-reserved initiation attempts with HTTP 409.
    3. Validates remaining quota (completed + reserved/active seconds).
    4. Writes durable reservation (`status='initiating'`, `reserved_seconds=hold`,
       `reservation_expires_at=now + hold + grace`).
    5. Commits immediately so the DB row lock is released BEFORE calling Twilio.

    Returns the exact `hold_seconds` reserved (must be passed as Twilio `time_limit`).
    """
    lock_organization_for_quota(db, organization_id)

    db.refresh(agent_call)
    if agent_call.provider_call_id or agent_call.status in (
        "initiating",
        "initiated",
        "ringing",
        "in-progress",
        "completed",
    ):
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This call has already been initiated",
        )

    try:
        remaining_seconds = enforce_call_minute_limit(db, organization_id, lock=False)
    except HTTPException:
        db.rollback()
        raise

    cap = max_reserve_seconds if max_reserve_seconds is not None and max_reserve_seconds > 0 else DEFAULT_OUTBOUND_RESERVATION_SECONDS
    hold_seconds = min(remaining_seconds, cap)
    if hold_seconds <= 0:
        db.rollback()
        raise HTTPException(
            status_code=403,
            detail="No remaining call quota available to initiate this call.",
        )

    now_utc = datetime.now(timezone.utc)
    if not getattr(agent_call, "correlation_id", None):
        agent_call.correlation_id = uuid.uuid4().hex
    agent_call.status = "initiating"
    agent_call.reserved_seconds = hold_seconds
    agent_call.reservation_expires_at = now_utc + timedelta(
        seconds=hold_seconds + RESERVATION_GRACE_SECONDS
    )
    db.commit()
    db.refresh(agent_call)
    return hold_seconds


def release_call_reservation(
    db: Session,
    agent_call: AgentCall,
    *,
    mark_failed: bool = True,
) -> None:
    """Safely releases a call's quota reservation on confirmed provider failure."""
    try:
        db.rollback()
        db.refresh(agent_call)
        if agent_call.status in TERMINAL_CALL_STATUSES:
            agent_call.reserved_seconds = 0
            agent_call.reservation_expires_at = None
            db.commit()
            db.refresh(agent_call)
            return
        agent_call.reserved_seconds = 0
        agent_call.reservation_expires_at = None
        if mark_failed and agent_call.status == "initiating":
            agent_call.status = "failed"
        db.commit()
        db.refresh(agent_call)
    except Exception:
        db.rollback()
        raise


def reconcile_stale_call_reservations(
    db: Session,
    *,
    organization_id: Optional[int] = None,
    now_utc: Optional[datetime] = None,
    batch_size: int = 25,
    claim_lease_seconds: int = RECONCILIATION_CLAIM_LEASE_SECONDS,
    lookup_provider_call=None,
) -> Dict[str, int]:
    """Safely and idempotently reconciles expired `initiating` reservations.

    Uses a durable lease claim on `reservation_expires_at` so:
      1. Phase A locks up to `batch_size` rows with `FOR UPDATE SKIP LOCKED` on
         PostgreSQL, extends `reservation_expires_at` by `claim_lease_seconds`,
         and COMMITS immediately — releasing all DB locks before Twilio I/O.
      2. Concurrent workers cannot claim or issue redundant Twilio lookups for
         the same rows while the lease is active.
      3. Crashed workers never permanently strand rows: once the lease expires,
         another worker can reclaim the call safely.
      4. Phase B calls `lookup_provider_call()` with NO open DB lock.
      5. Phase C re-locks `Organization`, re-checks `call.status == 'initiating'`,
         and commits the final state idempotently.

    NEVER releases a reservation merely because `provider_call_id` is NULL.
    """
    now = _normalize_utc(now_utc) or datetime.now(timezone.utc)
    bounded_batch = max(1, int(batch_size))
    lease_seconds = max(10, int(claim_lease_seconds))
    counts: Dict[str, int] = {
        "checked": 0,
        "released_not_created": 0,
        "reconciled_terminal": 0,
        "reconciled_active": 0,
        "deferred_indeterminate": 0,
        "manual_reconciliation_required": 0,
    }

    if lookup_provider_call is None:
        peek_q = db.query(AgentCall).filter(
            AgentCall.status == "initiating",
            AgentCall.reservation_expires_at.isnot(None),
            AgentCall.reservation_expires_at <= now,
        )
        if organization_id is not None:
            peek_q = peek_q.filter(AgentCall.organization_id == organization_id)
        deferred_count = (
            peek_q.order_by(AgentCall.reservation_expires_at.asc(), AgentCall.id.asc())
            .limit(bounded_batch)
            .count()
        )
        counts["checked"] = deferred_count
        counts["deferred_indeterminate"] = deferred_count
        return counts

    # Phase A: atomically claim bounded batch and commit lease immediately
    query = db.query(AgentCall).filter(
        AgentCall.status == "initiating",
        AgentCall.reservation_expires_at.isnot(None),
        AgentCall.reservation_expires_at <= now,
    )
    if organization_id is not None:
        query = query.filter(AgentCall.organization_id == organization_id)

    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    dialect_name = getattr(getattr(bind, "dialect", None), "name", None)
    if dialect_name and dialect_name != "sqlite":
        query = query.with_for_update(skip_locked=True)

    claimed_calls = (
        query.order_by(AgentCall.reservation_expires_at.asc(), AgentCall.id.asc())
        .limit(bounded_batch)
        .all()
    )
    claim_until = now + timedelta(seconds=lease_seconds)
    claimed_refs = []
    for call in claimed_calls:
        call.reservation_expires_at = claim_until
        claimed_refs.append((call.id, call.organization_id))
    if claimed_refs:
        db.commit()
    else:
        db.rollback()
        return counts

    counts["checked"] = len(claimed_refs)

    # Phase B & C: look up provider WITHOUT open lock, then lock org and finalize
    for call_id, org_id in claimed_refs:
        call = db.query(AgentCall).filter(AgentCall.id == call_id).first()
        if call is None:
            continue

        # Release read transaction before external provider call
        db.commit()

        try:
            provider_state = lookup_provider_call(call)
        except Exception as exc:
            logger.warning(
                "Reservation lookup error [call_id=%s, org_id=%s, error=%s]",
                call_id,
                org_id,
                type(exc).__name__,
            )
            counts["deferred_indeterminate"] += 1
            continue

        if not isinstance(provider_state, dict):
            counts["deferred_indeterminate"] += 1
            continue

        if provider_state.get("manual_reconciliation_required"):
            counts["manual_reconciliation_required"] += 1

        state_status = (provider_state.get("status") or "").strip().lower()
        provider_sid = (provider_state.get("provider_call_id") or "").strip()
        duration = provider_state.get("duration")

        # Re-lock org row before mutating reservation state
        lock_organization_for_quota(db, org_id)
        db.refresh(call)
        if call.status != "initiating":
            db.commit()
            continue

        if state_status == "not_found":
            call.status = "failed"
            call.reserved_seconds = 0
            call.reservation_expires_at = None
            db.commit()
            counts["released_not_created"] += 1
            continue

        if provider_sid and not call.provider_call_id:
            call.provider_call_id = provider_sid

        if state_status in TERMINAL_CALL_STATUSES:
            call.status = state_status
            if call.duration is None and isinstance(duration, int) and duration >= 0:
                call.duration = duration
            call.reserved_seconds = 0
            call.reservation_expires_at = None
            db.commit()
            counts["reconciled_terminal"] += 1
            continue

        if state_status in ("queued", "initiated", "ringing", "in-progress"):
            call.status = state_status
            # Keep reserved_seconds intact for active/potentially active calls!
            db.commit()
            counts["reconciled_active"] += 1
            continue

        db.commit()
        counts["deferred_indeterminate"] += 1

    if counts["checked"] > 0:
        logger.info(
            "Stale reservation reconciliation complete "
            "[checked=%s, active=%s, terminal=%s, released=%s, deferred=%s, manual=%s]",
            counts["checked"],
            counts["reconciled_active"],
            counts["reconciled_terminal"],
            counts["released_not_created"],
            counts["deferred_indeterminate"],
            counts["manual_reconciliation_required"],
        )

    return counts
