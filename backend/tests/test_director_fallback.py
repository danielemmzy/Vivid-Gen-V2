"""Free-tier model chain behavior for the AI Director.

Free OpenRouter tiers queue requests and sometimes reject one outright, so
`planner.create_production_plan` walks a primary + fallback chain. These tests
pin the parts that must not regress: order, dedupe, bounded behavior, and the
one failure that must never trigger a second paid-ish call (a missing key).

Each test replaces `_request_plan`, so nothing here touches the network.
"""
from types import SimpleNamespace

import httpx
import pytest
from openai import RateLimitError

from app.core.config import settings
from app.core.exceptions import VividGenError
from app.orchestration import planner
from app.orchestration.production_plan import ProductionPlan, ScenePlan


def _plan() -> ProductionPlan:
    return ProductionPlan(
        project_type="product_video",
        title="Health 101",
        duration_seconds=15,
        scenes=[
            ScenePlan(
                scene_number=1,
                duration_seconds=5,
                purpose="hook",
                visual_prompt="Close-up of the product on a windowsill at sunrise.",
            ),
            ScenePlan(
                scene_number=2,
                duration_seconds=5,
                purpose="detail",
                visual_prompt="Macro shot of the label turning in soft light.",
            ),
            ScenePlan(
                scene_number=3,
                duration_seconds=5,
                purpose="cta",
                visual_prompt="Product centered on a clean tabletop, slow push in.",
            ),
        ],
    )


@pytest.fixture
def director(monkeypatch):
    """Neutralize the network client and record which models were attempted."""
    monkeypatch.setattr(planner, "get_llm_client", lambda: object())
    attempted: list[str] = []

    def install(behaviors):
        async def fake_request(client, model, user_message):
            attempted.append(model)
            outcome = behaviors[model]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(planner, "_request_plan", fake_request)

    return install, attempted


async def _call():
    return await planner.create_production_plan(prompt="health product video", duration_seconds=15)


def test_chain_puts_the_primary_model_first_and_dedupes(monkeypatch):
    monkeypatch.setattr(settings, "director_model", "primary:free")
    monkeypatch.setattr(settings, "director_fallback_models", ["fallback:free", "primary:free", " second:free "])

    assert planner.director_model_chain() == ["primary:free", "fallback:free", "second:free"]


def test_sdk_retries_are_disabled_once_a_chain_exists(monkeypatch):
    """Worst-case wait must stay bounded: chain_length * timeout, not
    chain_length * (retries + 1) * timeout."""
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    monkeypatch.setattr(settings, "director_timeout_seconds", 30.0)
    monkeypatch.setattr(settings, "director_max_retries", 2)

    monkeypatch.setattr(settings, "director_fallback_models", [])
    assert planner.get_llm_client().max_retries == 2

    monkeypatch.setattr(settings, "director_fallback_models", ["fallback:free"])
    assert planner.get_llm_client().max_retries == 0

    # A duplicate of the primary is not a second attempt, so retries stay on.
    monkeypatch.setattr(settings, "director_fallback_models", [settings.director_model])
    assert planner.get_llm_client().max_retries == 2


async def test_primary_failure_falls_back_to_the_next_free_model(monkeypatch, director):
    install, attempted = director
    monkeypatch.setattr(settings, "director_model", "primary:free")
    monkeypatch.setattr(settings, "director_fallback_models", ["fallback:free"])
    recovered = _plan()
    install({
        "primary:free": planner.PlannerError("AI Director timed out", details={"timeout_seconds": 90}),
        "fallback:free": recovered,
    })

    result = await _call()

    assert attempted == ["primary:free", "fallback:free"]
    assert result.title == recovered.title


async def test_invalid_output_also_falls_back(monkeypatch, director):
    install, attempted = director
    monkeypatch.setattr(settings, "director_model", "primary:free")
    monkeypatch.setattr(settings, "director_fallback_models", ["fallback:free"])
    install({
        "primary:free": planner.InvalidPlanError("AI Director returned an invalid plan"),
        "fallback:free": _plan(),
    })

    await _call()

    assert attempted == ["primary:free", "fallback:free"]


async def test_last_failure_is_raised_after_the_chain_is_exhausted(monkeypatch, director):
    install, attempted = director
    monkeypatch.setattr(settings, "director_model", "primary:free")
    monkeypatch.setattr(settings, "director_fallback_models", ["fallback:free"])
    install({
        "primary:free": planner.PlannerError("AI Director timed out"),
        "fallback:free": planner.PlannerError("AI Director request failed"),
    })

    with pytest.raises(planner.PlannerError) as excinfo:
        await _call()

    assert attempted == ["primary:free", "fallback:free"]
    assert "request failed" in excinfo.value.message


async def test_missing_configuration_does_not_walk_the_chain(monkeypatch, director):
    install, attempted = director
    monkeypatch.setattr(settings, "director_model", "primary:free")
    monkeypatch.setattr(settings, "director_fallback_models", ["fallback:free"])
    install({
        "primary:free": planner.PlannerError("AI Director is not configured", details={"missing": "OPENAI_API_KEY"}),
        "fallback:free": _plan(),
    })

    with pytest.raises(planner.PlannerError):
        await _call()

    # A missing key fails identically for every model; retrying only adds wait.
    assert attempted == ["primary:free"]


async def test_retries_are_bounded_to_the_configured_chain(monkeypatch, director):
    install, attempted = director
    monkeypatch.setattr(settings, "director_model", "a:free")
    monkeypatch.setattr(settings, "director_fallback_models", ["b:free", "c:free"])
    install({
        "a:free": planner.PlannerError("timeout"),
        "b:free": planner.PlannerError("timeout"),
        "c:free": planner.InvalidPlanError("no tool call"),
    })

    with pytest.raises(VividGenError):
        await _call()

    # Three configured models, three calls: no unbounded retry loop.
    assert attempted == ["a:free", "b:free", "c:free"]


def _rate_limited_client(message: str = "Rate limit exceeded: free-models-per-day"):
    """A client whose only model call is rejected with a real 429.

    Built with the SDK's own RateLimitError so the mapping is exercised through
    the same exception type a live free-tier call raises.
    """
    request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    error = RateLimitError(
        message,
        response=httpx.Response(429, request=request),
        body={"error": {"code": 429, "message": message}},
    )

    class _Completions:
        async def create(self, **_kwargs):
            raise error

    return SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))


async def test_a_rate_limited_free_model_explains_itself_to_the_user():
    """A 429 used to surface as the same "request failed" as a broken response.

    That sent the user into a retry loop that could not succeed until the
    provider's daily reset, so the message has to name the real condition.
    """
    client = _rate_limited_client()

    with pytest.raises(planner.PlannerError) as excinfo:
        await planner._request_plan(client, "primary:free", "brief")

    assert "rate-limited" in excinfo.value.message
    assert excinfo.value.details["model"] == "primary:free"
    # The raw provider cause is kept for logs/support, not shown as the reason.
    assert "free-models-per-day" in excinfo.value.details["cause"]


async def test_a_rate_limited_model_still_falls_back(monkeypatch, director):
    # A different provider has its own quota, so a 429 must not end the chain.
    install, attempted = director
    monkeypatch.setattr(settings, "director_model", "primary:free")
    monkeypatch.setattr(settings, "director_fallback_models", ["fallback:free"])
    install({
        "primary:free": planner.PlannerError(
            "The free AI Director models are rate-limited right now.",
            details={"model": "primary:free"},
        ),
        "fallback:free": _plan(),
    })

    await _call()

    assert attempted == ["primary:free", "fallback:free"]
