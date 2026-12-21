"""Project keyset identity, using the existing opaque pagination codec.

The discriminator binds the cursor to the resource, the authenticated owner and
the archive scope. Repository owner scoping remains the authorization boundary.
"""
from datetime import datetime

from app.core.exceptions import InvalidGenerationParamsError
from app.services.generation.cursor import decode_generation_cursor, encode_generation_cursor


def _scope(user_id: str, archived: bool) -> str:
    """Cursor discriminator: archive and active pages never share a cursor."""
    return f"project:{user_id}:{'archived' if archived else 'active'}"


def encode_project_cursor(
    *, user_id: str, created_at: datetime, project_id: str,
    query: str | None, status: str | None, archived: bool = False,
) -> str:
    return encode_generation_cursor(
        created_at=created_at, generation_id=project_id,
        query=query, generation_type=_scope(user_id, archived), status=status or "",
    )


def decode_project_cursor(
    cursor: str, *, user_id: str, query: str | None, status: str | None,
    archived: bool = False,
) -> tuple[datetime, str]:
    try:
        return decode_generation_cursor(
            cursor, query=query, generation_type=_scope(user_id, archived),
            status=status or "",
        )
    except InvalidGenerationParamsError as exc:
        raise InvalidGenerationParamsError(
            "Project page cursor is invalid or does not match the owner and active filters",
        ) from exc
