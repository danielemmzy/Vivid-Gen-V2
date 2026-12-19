# Public Generation API Redaction Plan

> **For agentic workers:** Use the native implementation workflow; complete each test and verification step before committing.

**Goal:** Keep provider economics and raw provider failure details out of customer-facing model, estimate, and generation responses.

**Architecture:** Preserve provider accounting and diagnostic data in backend records and authorized operational workflows. Project public response schemas onto user-facing credit, model capability, status, and safe failure fields; keep `PROVIDER_OUTCOME_UNKNOWN` available for the existing under-review UI state.

**Tech Stack:** FastAPI, Pydantic, SQLAlchemy mapper, Next.js server-action TypeScript types, pytest.

**Spec:** `docs/WORKFLOW_SPECIFICATIONS.md` and `docs/audits/2026-12-08_STITCH_SCREEN_TO_V2_MAPPING.md`.

## Global Constraints

- Do not alter provider accounting, stored costs, billing, or worker diagnostics.
- Do not reveal provider cost, raw provider identifiers, or raw error messages to customer API consumers.
- Keep user-visible credit estimates, supported model capability settings, and the provider-outcome-under-review state.
- Do not start services or connect to a database.

## Review Focus

- Unknown provider outcomes must remain distinguishable without returning provider callback text.
- New and legacy API clients must not receive hidden fields through Pydantic serialization.
- Model choices must keep all fields the UI actually uses after internal catalog details are removed.
- Production estimate responses must retain the quoted credit total and relevant user-selected output settings.
- Operational cost/accounting fields must remain stored and available internally.

## Files

- Modify `backend/app/schemas/generation.py`, `backend/app/mappers/generation.py`, and `backend/app/routers/models.py`.
- Modify `frontend/src/actions/generation.ts` and `frontend/src/actions/models.ts` to match public payloads.
- Add `backend/tests/test_public_generation_api.py`.
- Update the roadmap and Stitch mapping with source-level verification and remaining runtime limits.

## Task 1: Public response shape

- [ ] Add failing schema and mapper tests for generation, generation estimate, production estimate, and model catalog redaction.
- [ ] Run the focused tests and confirm they fail because sensitive fields are currently exposed.
- [ ] Remove provider economics and raw messages from public schemas/catalog projection; map only safe error codes.
- [ ] Update frontend response types to the public contract.
- [ ] Run focused tests, relevant backend unit suite, frontend unit tests, typecheck, and lint.
- [ ] Update the documentation with remaining browser/provider verification limits.
- [ ] Review and commit only this implementation and its tests/docs; push the current feature branch.
