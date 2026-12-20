# Stitch visual-fidelity harness

Maintained, executable evidence for the approved Google Stitch launch designs.
The approved frames are the visual source of truth; this harness measures how
far the real application is from them. It does not declare acceptance — a human
reviewer reads the measurements.

## Inputs

| Input | Location |
| --- | --- |
| Approved frames (`screen.png`) and exports (`code.html`) | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/<artifact-id>/` |
| Launch inventory (35 artifacts) + 23 approved exclusions | `frontend/scripts/visual/stitch-inventory.mjs` (mirrors `docs/audits/2026-12-08_STITCH_SCREEN_TO_V2_MAPPING.md`) |
| Application under test | a running V2 frontend (`--base-url`) |
| Authenticated session | Playwright `storageState` JSON (`--session-state`) |
| Deterministic fixtures | `--fixtures` JSON emitted by `backend/scripts/seed_visual_fixtures.py` |

## Commands

```bash
# 0. seed contained fixtures into a throwaway database
python backend/scripts/seed_visual_fixtures.py \
  --database-url postgresql://<role>@127.0.0.1:<port>/<db> \
  --user-id <authenticated-user-id> \
  --emit /tmp/vgv/fixtures.json \
  --i-understand-this-is-a-throwaway-db

RUN=docs/audits/evidence/stitch-visual/$(date +%Y-%m-%d)-run

# 1. capture the real application at each reference viewport
node scripts/visual/capture.mjs --base-url http://127.0.0.1:3001 \
  --session-state /tmp/vgv/storage-state.json --fixtures /tmp/vgv/fixtures.json --out $RUN

# 2. pixel comparison evidence (side-by-side, overlay, difference, metrics)
node scripts/visual/compare.mjs --run $RUN

# 3. structural design fingerprint: reference HTML vs live DOM
node scripts/visual/geometry.mjs --base-url http://127.0.0.1:3001 \
  --session-state /tmp/vgv/storage-state.json --fixtures /tmp/vgv/fixtures.json --out $RUN

# 4. responsive overflow audit
node scripts/visual/audit-overflow.mjs --base-url http://127.0.0.1:3001 \
  --session-state /tmp/vgv/storage-state.json --fixtures /tmp/vgv/fixtures.json --out $RUN
```

All four commands are safe: they read application views, open one dialog
(`brand_kit_editor_modal`), and never submit a generation, payment or upload.

## What the outputs mean

| File | Meaning |
| --- | --- |
| `capture-manifest.json` | Exact source SHA, dirty-tree flag, route, viewport, state and console errors per artifact |
| `app/<id>.png` | The real application at the reference viewport |
| `app/<id>.side-by-side.png` | Reference (left) and application (right) |
| `app/<id>.overlay.png` | 50% overlay |
| `app/<id>.diff.png` | Absolute per-channel difference, amplified 3× |
| `comparison.json` | Mean absolute channel delta, differing-pixel ratio and difference box |
| `geometry.json` | Surface / typography / radius / border palettes and shell geometry for the reference **and** the application, plus per-item deltas |
| `overflow.json` | Horizontal-overflow audit for every launch route |

**Pixel-difference ratios are not acceptance.** Reference frames contain invented
sample content (project names, credit counts, provider telemetry), so a whole-frame
ratio always reflects content mismatch as well as design mismatch. Use
`geometry.json` for design-system deltas, the side-by-side images for composition,
and independent review for acceptance.

Fixtures differ from the frames' sample data by design: V2 must not fabricate
balances, provider telemetry, GPU/queue metrics or prices that no contract
supplies. Missing references and unresolved commercial values are recorded per
artifact in `stitch-inventory.mjs` (`blocked`).
