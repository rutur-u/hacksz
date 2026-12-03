"""Runtime settings staff can change from the admin panel."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import services
from app.api.deps import require_roles
from app.db import get_db
from app.models import Role, User
from app.schemas import GoatCounterSettings

router = APIRouter(prefix="/admin/settings", tags=["settings"])

staff_only = require_roles(Role.ADMIN, Role.SUPERADMIN)


@router.get("")
def read_settings(
    user: User = Depends(staff_only),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Current admin-set values; empty means the environment fallback applies."""
    return {
        "goatcounter_code": services.site_settings(db).get(
            services.GOATCOUNTER_SETTING, ""
        )
    }


@router.put("")
def update_settings(
    payload: GoatCounterSettings,
    user: User = Depends(staff_only),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Save the GoatCounter site code; an empty value removes the override."""
    stored = services.set_goatcounter_code(db, payload.goatcounter_code)
    return {"goatcounter_code": stored}
