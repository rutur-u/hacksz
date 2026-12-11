"""Image upload endpoint used by the news editor.

Images are stored as rows in ``media_assets`` rather than files on disk: the
Render filesystem is ephemeral, so anything written under ``static/uploads``
disappears on the next redeploy. The bytes are served by ``GET /media/{token}``
with a one-year immutable cache, which keeps working on SQLite and Postgres.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.db import get_db
from app.models import MediaAsset, Role, User

router = APIRouter(prefix="/uploads", tags=["uploads"])

STAFF_ROLES = (Role.ADMIN, Role.SUPERADMIN)

MAX_BYTES = 2 * 1024 * 1024  # 2 MB
CHUNK_BYTES = 64 * 1024

# The format is decided from the bytes, never from the client-supplied header:
# a renamed .exe must not be stored and served back as an image.
SIGNATURES = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def _detect_content_type(head: bytes) -> str | None:
    """Return the image type for a known signature, or None to reject the file."""
    for signature, content_type in SIGNATURES:
        if head.startswith(signature):
            return content_type
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_image(
    image: UploadFile = File(...),
    user: User = Depends(require_roles(*STAFF_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Store one image and return the permanent URL to put in a news post."""
    buffer = bytearray()
    while chunk := await image.read(CHUNK_BYTES):
        buffer.extend(chunk)
        if len(buffer) > MAX_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Image must be 2 MB or smaller",
            )
    if not buffer:
        raise HTTPException(status_code=422, detail="The uploaded file is empty")

    data = bytes(buffer)
    content_type = _detect_content_type(data[:16])
    if content_type is None:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only JPG, PNG, WEBP or GIF images are allowed",
        )

    asset = MediaAsset(
        token=secrets.token_urlsafe(12),
        content_type=content_type,
        size_bytes=len(data),
        data=data,
        uploaded_by_id=user.id,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return {"image_url": f"/media/{asset.token}", "filename": image.filename or ""}
