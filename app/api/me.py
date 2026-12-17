"""Personal endpoints for the signed-in account."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import schemas, services
from app.api.deps import get_current_user
from app.db import get_db
from app.models import User

router = APIRouter(prefix="/me", tags=["me"])


@router.get("/events", response_model=schemas.MyEventList)
def my_events(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> schemas.MyEventList:
    """Dated events the signed-in person signed up for, including past ones."""
    items = services.my_events(db, user)
    return schemas.MyEventList(items=items, total=len(items))
