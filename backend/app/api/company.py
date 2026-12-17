from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.models.user import User
from backend.app.schemas.company import (
    CompanyCreate,
    CompanyResponse,
    CompanyUpdate,
    CompanyListResponse,
)
from backend.app.schemas.contact import ContactListResponse
from backend.app.services.company import (
    create_company,
    get_companies,
    update_company,
    delete_company,
)
from backend.app.services.contact import get_company_contacts
from backend.app.utils.dependencies import get_current_user, get_current_org_admin_user

router = APIRouter(
    prefix="/companies",
    tags=["Companies"],
)


@router.post(
    "/",
    response_model=CompanyResponse,
)
def create_new_company(
    company: CompanyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return create_company(
        db,
        company,
        current_user,
    )


@router.get(
    "/",
    response_model=CompanyListResponse,
)
def list_companies(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_companies(
        db=db,
        current_user=current_user,
        page=page,
        limit=limit,
        search=search,
    )


@router.get(
    "/{company_id}/contacts",
    response_model=ContactListResponse,
)
def list_company_contacts(
    company_id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_company_contacts(
        db=db,
        company_id=company_id,
        current_user=current_user,
        page=page,
        limit=limit,
    )


@router.put(
    "/{company_id}",
    response_model=CompanyResponse,
)
def edit_company(
    company_id: int,
    company: CompanyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return update_company(
        db,
        company_id,
        company,
        current_user,
    )


@router.delete(
    "/{company_id}",
)
def remove_company(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_org_admin_user),
):
    return delete_company(
        db,
        company_id,
        current_user,
    )
