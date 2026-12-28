from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.app.models.organization import Organization
from backend.app.models.user import User
from backend.app.schemas.organization import OrganizationCreate, OrganizationUpdate


def create_organization(
    db: Session,
    organization: OrganizationCreate,
    current_user: User,
):
    if current_user.organization_id is not None:
        raise HTTPException(
            status_code=400,
            detail="User already belongs to an organization",
        )

    slug = organization.name.lower().replace(" ", "-")

    existing = (
        db.query(Organization)
        .filter(Organization.slug == slug)
        .first()
    )

    if existing:
        raise HTTPException(
            status_code=400,
            detail="Organization already exists",
        )

    now_utc = datetime.now(timezone.utc)
    trial_end = now_utc + timedelta(days=7)
    if trial_end <= now_utc:
        raise ValueError("Invalid trial window: trial_ends_at must be after trial_started_at")
    db_organization = Organization(
        name=organization.name,
        slug=slug,
        plan="free",
        trial_started_at=now_utc,
        trial_ends_at=trial_end,
    )

    db.add(db_organization)
    db.flush()

    current_user.organization_id = db_organization.id
    current_user.role = "owner"

    db.commit()

    db.refresh(db_organization)
    db.refresh(current_user)

    return db_organization


def get_current_organization(
    db: Session,
    current_user: User,
) -> Organization:
    if current_user.organization_id is None:
        raise HTTPException(
            status_code=400,
            detail="User is not assigned to any organization",
        )

    organization = (
        db.query(Organization)
        .filter(Organization.id == current_user.organization_id)
        .first()
    )
    if not organization:
        raise HTTPException(status_code=404, detail="Organization not found")
    return organization


def update_current_organization(
    db: Session,
    organization_data: OrganizationUpdate,
    current_user: User,
) -> Organization:
    organization = get_current_organization(db, current_user)
    if current_user.role not in ("owner", "admin"):
        raise HTTPException(
            status_code=403,
            detail="Admin or owner access required",
        )

    cleaned_name = organization_data.name.strip()
    if not cleaned_name:
        raise HTTPException(status_code=400, detail="Organization name cannot be blank")

    slug = cleaned_name.lower().replace(" ", "-")
    existing = (
        db.query(Organization)
        .filter(Organization.slug == slug, Organization.id != organization.id)
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Organization already exists")

    organization.name = cleaned_name
    organization.slug = slug
    db.commit()
    db.refresh(organization)
    return organization


def get_organization_members(
    db: Session,
    current_user: User,
) -> list[User]:
    if current_user.organization_id is None:
        raise HTTPException(
            status_code=400,
            detail="User is not assigned to any organization",
        )

    return (
        db.query(User)
        .filter(User.organization_id == current_user.organization_id)
        .order_by(User.id.asc())
        .all()
    )