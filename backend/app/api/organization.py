
from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.schemas.organization import (
    OrganizationCreate,
    OrganizationUpdate,
    OrganizationResponse,
)
from backend.app.schemas.user import UserResponse
from backend.app.services.organization import (
    create_organization as create_organization_service,
    get_current_organization as get_current_organization_service,
    update_current_organization as update_current_organization_service,
    get_organization_members as get_organization_members_service,
)
from backend.app.utils.dependencies import get_current_user
from backend.app.models.user import User

router = APIRouter(
    prefix="/organizations",
    tags=["Organizations"],
)


@router.post(
    "/",
    response_model=OrganizationResponse,
)
def create_organization(
    organization: OrganizationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return create_organization_service(
        db,
        organization,
        current_user,
    )


@router.get(
    "/current",
    response_model=OrganizationResponse,
)
def get_current_organization(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_current_organization_service(db, current_user)


@router.put(
    "/current",
    response_model=OrganizationResponse,
)
def update_current_organization(
    organization: OrganizationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return update_current_organization_service(db, organization, current_user)


@router.get(
    "/members",
    response_model=List[UserResponse],
)
def list_organization_members(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_organization_members_service(db, current_user)
