"""Image upload endpoint used by the news editor.

Staff upload a photo, it is saved under /static/uploads and a public URL is
returned. Render's filesystem is ephemeral, so uploaded files do not survive a
redeploy — for the hackathon pilot this is acceptable; swap to S3/R2 later.
"""

from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.api.deps import require_roles
from app.models import Role, User

router = APIRouter(prefix="/uploads", tags=["uploads"])

STAFF_ROLES = (Role.ADMIN, Role.SUPERADMIN)

MAX_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
EXTENSION_BY_TYPE = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

UPLOAD_DIR = Path(__file__).resolve().parent.parent / "static" / "uploads"


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_image(
    image: UploadFile = File(...),
    _: User = Depends(require_roles(*STAFF_ROLES)),
) -> dict[str, str]:
    """Accept one image and return its public URL under /static/uploads."""
    if image.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only JPG, PNG, WEBP or GIF images are allowed",
        )

    data = await image.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Image must be smaller than 5 MB",
        )
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Empty file"
        )

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    filename = secrets.token_hex(12) + EXTENSION_BY_TYPE[image.content_type]
    target = UPLOAD_DIR / filename
    target.write_bytes(data)

    return {"image_url": f"/static/uploads/{filename}", "filename": filename}
