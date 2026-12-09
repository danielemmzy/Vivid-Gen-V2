from sqlalchemy.dialects import postgresql

from app.repository.generations import GenerationRepository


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


async def test_generation_search_is_user_scoped_escapes_wildcards_and_filters_type_and_status():
    session = CapturingSession()

    result = await GenerationRepository(session).list_for_user(
        "user-generation-search",
        limit=21,
        offset=0,
        query="Launch 100%_",
        generation_type="text_to_video",
        status="processing",
    )

    compiled = session.statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert result == []
    assert "generation.user_id =" in sql
    assert "generation.type =" in sql
    assert "generation.status IN" in sql
    assert "generation.title ILIKE" in sql
    assert "generation.model_id ILIKE" in sql
    assert "ESCAPE" in sql
    assert any("Launch 100\\%\\_" in str(value) for value in compiled.params.values())
