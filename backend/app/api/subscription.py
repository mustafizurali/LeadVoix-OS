import os
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.models.subscription import Subscription
from backend.app.models.user import User
from backend.app.schemas.subscription import SubscriptionResponse
from backend.app.services.subscription import (
    PLAN_CONFIG,
    cancel_razorpay_subscription,
    confirm_subscription_payment,
    create_razorpay_subscription,
    get_organization_usage,
    process_razorpay_webhook_event,
    verify_razorpay_webhook_signature,
)
from backend.app.utils.dependencies import get_current_org_admin_user, get_current_user


router = APIRouter(
    prefix="/subscriptions",
    tags=["Subscriptions"],
)


class CancelSubscriptionRequest(BaseModel):
    cancel_at_period_end: bool = True


class VerifyPaymentRequest(BaseModel):
    razorpay_payment_id: str = Field(..., min_length=1)
    razorpay_subscription_id: str = Field(..., min_length=1)
    razorpay_signature: str = Field(..., min_length=1)


@router.get("/plans")
def list_plans():
    return PLAN_CONFIG


@router.get("/current")
def get_current_subscription(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.organization_id is None:
        raise HTTPException(
            status_code=400,
            detail="User is not assigned to any organization",
        )
    usage = get_organization_usage(db, current_user.organization_id)
    sub = usage["subscription"]
    return {
        "plan": usage["plan"],
        "plan_details": usage["plan_details"],
        "agents_used": usage["agents_used"],
        "minutes_used": usage["minutes_used"],
        "is_expired": usage["is_expired"],
        "subscription": SubscriptionResponse.model_validate(sub) if sub else None,
    }


@router.get("/history", response_model=List[SubscriptionResponse])
def get_subscription_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.organization_id is None:
        raise HTTPException(
            status_code=400,
            detail="User is not assigned to any organization",
        )
    return (
        db.query(Subscription)
        .filter(Subscription.organization_id == current_user.organization_id)
        .order_by(Subscription.created_at.desc(), Subscription.id.desc())
        .all()
    )


@router.post("/create")
def create_subscription(
    plan: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_org_admin_user),
):
    organization_id = current_user.organization_id
    allowed_plans = {"starter", "growth", "scale"}
    normalized_plan = plan.lower().strip()

    if normalized_plan not in allowed_plans:
        raise HTTPException(
            status_code=400,
            detail="Invalid subscription plan",
        )

    try:
        razorpay_subscription = create_razorpay_subscription(
            plan=normalized_plan,
            total_count=12,
            customer_notify=True,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=500,
            detail=str(error),
        )
    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Failed to create Razorpay subscription",
        )

    subscription = Subscription(
        organization_id=organization_id,
        provider="razorpay",
        provider_subscription_id=razorpay_subscription.get("id"),
        plan=normalized_plan,
        status=razorpay_subscription.get("status", "created"),
        cancel_at_period_end=False,
    )

    db.add(subscription)
    db.commit()
    db.refresh(subscription)

    return {
        "subscription_id": subscription.id,
        "razorpay_subscription_id": subscription.provider_subscription_id,
        "razorpay_key_id": os.getenv("RAZORPAY_KEY_ID", "").strip() or None,
        "short_url": razorpay_subscription.get("short_url"),
        "plan": subscription.plan,
        "status": subscription.status,
    }


@router.post("/verify-payment")
def verify_payment(
    payload: VerifyPaymentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_org_admin_user),
):
    result = confirm_subscription_payment(
        db=db,
        organization_id=current_user.organization_id,
        razorpay_payment_id=payload.razorpay_payment_id,
        razorpay_subscription_id=payload.razorpay_subscription_id,
        razorpay_signature=payload.razorpay_signature,
    )
    return {
        "status": result["status"],
        "detail": result["detail"],
        "subscription": SubscriptionResponse.model_validate(result["subscription"]),
    }


@router.post("/cancel", response_model=SubscriptionResponse)
def cancel_subscription(
    payload: CancelSubscriptionRequest = CancelSubscriptionRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_org_admin_user),
):
    subscription = (
        db.query(Subscription)
        .filter(
            Subscription.organization_id == current_user.organization_id,
            Subscription.status.in_(("created", "active", "past_due")),
        )
        .order_by(Subscription.created_at.desc(), Subscription.id.desc())
        .first()
    )
    if not subscription:
        raise HTTPException(status_code=404, detail="No active subscription found")

    if subscription.provider_subscription_id:
        try:
            cancel_razorpay_subscription(
                subscription.provider_subscription_id,
                cancel_at_cycle_end=payload.cancel_at_period_end,
            )
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
        except Exception:
            raise HTTPException(status_code=502, detail="Failed to cancel Razorpay subscription")

    if payload.cancel_at_period_end:
        subscription.cancel_at_period_end = True
    else:
        subscription.status = "cancelled"
        subscription.cancel_at_period_end = False

    db.commit()
    db.refresh(subscription)
    return subscription


@router.post("/webhook")
async def razorpay_webhook(
    request: Request,
    db: Session = Depends(get_db),
):
    raw_body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not verify_razorpay_webhook_signature(raw_body, signature):
        raise HTTPException(status_code=403, detail="Invalid Razorpay webhook signature")

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid webhook JSON payload")

    return process_razorpay_webhook_event(db, payload)
