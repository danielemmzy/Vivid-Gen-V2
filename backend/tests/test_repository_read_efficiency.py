from __future__ import annotations

import pytest
from sqlalchemy.dialects import postgresql

from app.repository.generations import GenerationRepository
from app.repository.projects import ProjectRepository


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return self.value if isinstance(self.value, list) else []


class _Session:
    def __init__(self, value=0):
        self.value = value
        self.statement = None

    async def execute(self, statement):
        self.statement = statement
        return _ScalarResult(self.value)


def _sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))


@pytest.mark.asyncio
async def test_project_count_queries_aggregate_without_hydrating_rows():
    session = _Session(value=7)

    result = await ProjectRepository(session).count_for_user("owner")

    assert result == 7
    select_clause = _sql(session.statement).split("FROM")[0]
    assert "count(" in select_clause and "project.id" in select_clause
    # A single aggregate column means no project rows are hydrated.
    assert "," not in select_clause


@pytest.mark.asyncio
async def test_character_count_queries_aggregate_without_hydrating_rows():
    session = _Session(value=4)

    result = await ProjectRepository(session).count_characters("project-1")

    assert result == 4
    select_clause = _sql(session.statement).split("FROM")[0]
    assert "count(" in select_clause and "character.id" in select_clause
    assert "," not in select_clause


@pytest.mark.asyncio
async def test_active_generation_count_aggregates_without_hydrating_rows():
    session = _Session(value=2)

    result = await GenerationRepository(session).count_active_for_user("owner")

    assert result == 2
    select_clause = _sql(session.statement).split("FROM")[0]
    assert "count(" in select_clause and "generation.id" in select_clause
    assert "," not in select_clause


@pytest.mark.asyncio
async def test_generation_list_selects_only_fields_serialized_by_list_response():
    session = _Session()

    await GenerationRepository(session).list_for_user("owner", limit=3, offset=6)

    sql = _sql(session.statement)
    assert "generation.prompt" not in sql
    assert "generation.metadata_json" not in sql
    assert "generation.input_s3_key" not in sql
    assert "generation.id" in sql
    assert "generation.output_s3_key" in sql


@pytest.mark.asyncio
async def test_project_list_selects_only_fields_serialized_by_list_response():
    session = _Session()

    await ProjectRepository(session).list_for_user("owner", limit=3, offset=6)

    sql = _sql(session.statement)
    select_clause = sql.split("FROM")[0]
    assert "project.user_id" not in select_clause
    assert "project.output_duration_seconds" not in select_clause
    assert "project.completed_at" not in select_clause
    assert "project.id" in select_clause
    assert "project.metadata_json" in select_clause
