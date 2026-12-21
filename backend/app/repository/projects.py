from datetime import datetime

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.models.project import Character, Project, Shot


def project_slot_lock_key(user_id: str) -> str:
    return f"vividgen:project-slot:{user_id}"


async def lock_owner_project_slot(session: AsyncSession, user_id: str) -> None:
    """Serialize the one-active-project invariant for one owner.

    Transaction-scoped PostgreSQL advisory lock, released on commit or rollback.
    Every operation that can add an active project for this owner takes it:

    * project creation (a new project is active from birth),
    * archive restore (the only transition from archived back to active),
    * planning/activation entry points that can move a finished project back
      into an active status.

    Tenant isolation is preserved: the key is derived only from the verified
    owner id, so different accounts never contend.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": project_slot_lock_key(user_id)},
    )


class ProjectRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_owned(self, project_id: str, user_id: str) -> Project | None:
        stmt = select(Project).where(Project.id == project_id, Project.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_id(self, project_id: str) -> Project | None:
        return await self.session.get(Project, project_id)

    async def list_for_user(
        self,
        user_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        query: str | None = None,
        status: str | None = None,
        cursor: tuple[datetime, str] | None = None,
        archived: bool = False,
    ) -> list[Project]:
        stmt = (
            select(Project).options(
                load_only(
                    Project.id,
                    Project.title,
                    Project.description,
                    Project.status,
                    Project.aspect_ratio,
                    Project.resolution,
                    Project.output_s3_key,
                    Project.error_message,
                    Project.metadata_json,
                    Project.current_production_id,
                    Project.rendered_revision,
                    Project.rendered_render_job_id,
                    Project.created_at,
                    Project.archived_at,
                )
            )
            .where(Project.user_id == user_id)
            # The library never mixes archived work into the active list: the
            # archive is a separate view bound to the same continuation rules.
            .where(
                Project.archived_at.is_not(None)
                if archived
                else Project.archived_at.is_(None)
            )
            .order_by(Project.created_at.desc(), Project.id.desc())
            .limit(limit)
            .offset(offset)
        )
        if query and query.strip():
            escaped = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            stmt = stmt.where(
                or_(
                    Project.title.ilike(pattern, escape="\\"),
                    Project.description.ilike(pattern, escape="\\"),
                )
            )
        if status:
            stmt = stmt.where(Project.status == status)
        if cursor:
            created_at, project_id = cursor
            stmt = stmt.where(or_(
                Project.created_at < created_at,
                and_(Project.created_at == created_at, Project.id < project_id),
            ))
        return list((await self.session.execute(stmt)).scalars().all())

    async def count_for_user(self, user_id: str) -> int:
        stmt = select(func.count(Project.id)).where(Project.user_id == user_id)
        return int((await self.session.execute(stmt)).scalar_one())

    async def count_active_for_user(
        self, user_id: str, *, active_statuses: tuple[str, ...]
    ) -> int:
        """Projects that count as occupying the single active slot (PD-77)."""
        stmt = (
            select(func.count(Project.id))
            .where(
                Project.user_id == user_id,
                Project.archived_at.is_(None),
                Project.status.in_(active_statuses),
            )
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def find_active_blocker(
        self,
        user_id: str,
        *,
        exclude_project_id: str,
        active_statuses: tuple[str, ...],
    ) -> Project | None:
        """Authoritative, database-wide authority check for the active slot.

        Deliberately not a page query: the previous implementation inspected only
        the newest page of projects, so an older active project outside that page
        could be missed. This scans every row owned by the caller (no limit) and
        returns one deterministic blocker for the conflict message.
        """
        stmt = (
            select(Project)
            .where(
                Project.user_id == user_id,
                Project.archived_at.is_(None),
                Project.status.in_(active_statuses),
                Project.id != exclude_project_id,
            )
            .order_by(Project.created_at.asc(), Project.id.asc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def lock_owner_project_slot(self, user_id: str) -> None:
        """Serialize the one-active-project invariant for one owner."""
        await lock_owner_project_slot(self.session, user_id)

    def add(self, project: Project) -> None:
        self.session.add(project)

    async def get_shots(self, project_id: str) -> list[Shot]:
        stmt = select(Shot).where(Shot.project_id == project_id).order_by(Shot.order_index)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_characters(self, project_id: str) -> list[Character]:
        """Was genuinely missing — the frontend kept characters in
        React-only state as a workaround, losing them on refresh even
        though they existed in the DB the whole time. Fixed this pass."""
        stmt = select(Character).where(Character.project_id == project_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_shot_owned(self, shot_id: str, project_id: str) -> Shot | None:
        stmt = select(Shot).where(Shot.id == shot_id, Shot.project_id == project_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_shot_owned_for_update(self, shot_id: str, project_id: str) -> Shot | None:
        stmt = (
            select(Shot)
            .where(Shot.id == shot_id, Shot.project_id == project_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    def add_shot(self, shot: Shot) -> None:
        self.session.add(shot)

    async def get_character_owned(self, character_id: str, project_id: str) -> Character | None:
        stmt = select(Character).where(Character.id == character_id, Character.project_id == project_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_characters(self, project_id: str) -> list[Character]:
        stmt = select(Character).where(Character.project_id == project_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def count_characters(self, project_id: str) -> int:
        stmt = select(func.count(Character.id)).where(Character.project_id == project_id)
        return int((await self.session.execute(stmt)).scalar_one())

    def add_character(self, character: Character) -> None:
        self.session.add(character)
