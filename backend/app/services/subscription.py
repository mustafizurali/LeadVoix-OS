from datetime import datetime, timezone
import hashlib
import hmac
import os
from typing import Any, Dict, Optional

from fastapi import HTTPException
import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.models.agent import Agent
from backend.app.models.agent_call import AgentCall
from backend.app.models.organization import Organization
from backend.app.models.subscription import Subscription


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


def _is_period_expired(subscription: Subscription) -> bool:
    end = getattr(subscription, "current_period_end", None)
    if not isinstance(end, datetime):
        return False
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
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
    effective_plan, latest_sub = get_effective_plan(db, organization_id)
    limits = PLAN_CONFIG.get(effective_plan, PLAN_CONFIG["free"])

    agents_used = (
        db.query(Agent)
        .filter(Agent.organization_id == organization_id, Agent.is_active == True)
        .count()
    )

    now_utc = datetime.now(timezone.utc)
    month_start = now_utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    raw_seconds = (
        db.query(func.coalesce(func.sum(AgentCall.duration), 0))
        .filter(
            AgentCall.organization_id == organization_id,
            AgentCall.created_at >= month_start,
        )
        .scalar()
    )
    seconds_used = raw_seconds if isinstance(raw_seconds, (int, float)) else 0
    minutes_used = round(float(seconds_used) / 60.0, 1)

    return {
        "plan": effective_plan,
        "plan_details": limits,
        "agents_used": agents_used,
        "minutes_used": minutes_used,
        "subscription": latest_sub,
        "is_expired": bool(latest_sub and latest_sub.status == "active" and _is_period_expired(latest_sub)),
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


def enforce_call_minute_limit(db: Session, organization_id: int) -> None:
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
    max_minutes = usage["plan_details"]["max_minutes"]
    if usage["minutes_used"] >= max_minutes:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Monthly call minute limit reached ({usage['minutes_used']}/{max_minutes} min) "
                f"for the {usage['plan']} plan. Upgrade your subscription to continue."
            ),
        )
