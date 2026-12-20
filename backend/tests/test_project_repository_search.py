from sqlalchemy.dialects import postgresql

from app.repository.projects import ProjectRepository


class FakeResult:
    def scalars(self):
        return self

    def all(self):
        return []


class CapturingSession:
    statement = None

    async def execute(self, statement):
        self.statement = statement
        return FakeResult()


async def test_project_search_is_user_scoped_escapes_wildcards_and_filters_status():
    session = CapturingSession()

    result = await ProjectRepository(session).list_for_user(
        "user-search-test",
        limit=21,
        offset=0,
        query="Launch 100%_",
        status="ready",
    )

    compiled = session.statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert result == []
    assert "project.user_id =" in sql
    assert "project.status =" in sql
    assert sql.count("ILIKE") == 2
    assert "ESCAPE" in sql
    assert any("Launch 100\\%\\_" in str(value) for value in compiled.params.values())


async def test_project_continuation_seeks_by_timestamp_and_unique_id():
    from datetime import UTC, datetime

    session = CapturingSession()
    created_at = datetime(2026, 12, 1, tzinfo=UTC)
    await ProjectRepository(session).list_for_user(
        "owner", limit=21, query="launch", status="ready", cursor=(created_at, "project-boundary"),
    )
    compiled = session.statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "ORDER BY core.project.created_at DESC, core.project.id DESC" in sql
    assert "core.project.created_at <" in sql
    assert "core.project.id <" in sql
    assert "project-boundary" in compiled.params.values()
    assert "owner" in compiled.params.values()
