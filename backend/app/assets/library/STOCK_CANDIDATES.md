# Stock asset candidates and the licence gate

**Status: nothing acquired. Zero stock files are in this pack.**

The approved starter library allows licensed stock alongside original work. That
part of the plan is not complete, and this document is the honest record of it:
which sources were checked, what their terms actually say, and the per-asset
checks a human must complete before any stock file may be committed.

A stock file may only enter `manifest.json` after its licence is verified and
recorded. Until then it stays on this page. The manifest schema is
`extra="forbid"` and has no review-state field, so there is deliberately no way
to ship an unverified entry "as pending" inside the catalog — it would either be
a fake approval or a schema violation. `pending_review` therefore means "listed
here, not in the manifest".

## What was verified

### Pexels — terms retrieved 2026-11-15

Source: <https://www.pexels.com/legal-pages/license/>

Quoted from the licence page at retrieval:

- "All photos and videos on Pexels are free to use."
- "Attribution is not required. Giving credit to the photographer or Pexels is
  not necessary but always appreciated."
- "You can modify the photos and videos from Pexels. Be creative and edit them
  as you like."

Prohibitions relevant to a video editor:

- "Identifiable people may not appear in a bad light or in a way that is
  offensive."
- "Don't sell unaltered copies of a photo or video, e.g. as a poster, print or
  on a physical product without modifying it first."
- "Don't imply endorsement of your product by people or brands on the imagery."
- "Don't redistribute or sell the photos and videos on other stock photo or
  wallpaper platforms."
- "Don't use the photos or videos as part of your trade-mark, design-mark,
  trade-name, business name or service mark."

Implication for this catalog: a Pexels clip used as a background *inside a
generated video* is a modified, in-product use, which the licence permits. The
"identifiable people" and "implied endorsement" clauses mean a person-centric
clip can still be wrong for a specific brand context, so that check is manual
and cannot be automated by a hash or a filename.

### Pixabay — **not verified**

<https://pixabay.com/service/license-summary/> returned **HTTP 403** to the
retrieval on 2026-11-15. No Pixabay content may be acquired on the strength of
remembered or third-party summaries of its licence. Treat Pixabay as
**unverified** until a human opens the page in a browser, reads the current
Content License, and records the retrieval date and the exact clauses here.

### Everything else

Unsplash, Freepik, Envato, Adobe Stock, and similar were **not** checked in this
session and are **unverified**. Some of them require a paid seat or forbid
redistribution inside a template library; a "free download" button is not a
licence record.

## Candidate slots (still unfilled)

These are slots where stock would add value the procedural pack cannot. They are
described, not sourced: no file, URL, or author is claimed for any of them.

| Slot | Category | Why stock over procedural | Suggested query |
| --- | --- | --- | --- |
| Paper / concrete texture detail | `images_backgrounds` | Real photographic grain reads better than synthetic noise at 1080p | `paper texture`, `concrete wall` |
| Product-on-desk b-roll still | `images_backgrounds` | Procedural backgrounds cannot imply real objects | `desk flatlay`, `studio product` |
| Hand-drawn sticker set | `icons_stickers` | A consistent illustrated hand is hard to fake procedurally | `doodle arrow`, `hand drawn star` |

Each slot would replace or complement an existing original entry; none is a gap
in the shipped 38.

## Per-asset checklist before commit

A stock file is eligible for `manifest.json` only when **every** box is ticked
and the evidence is pasted into this file:

1. [ ] Source page URL and the licence page URL, both with a retrieval date.
2. [ ] The licence text permits **commercial** use (not "personal use only").
3. [ ] The licence permits **modification** (the editor crops, tints, and
       composites).
4. [ ] The licence permits use **inside a product that users pay for**; some
       "free" licences only cover the licensee's own end product.
5. [ ] Redistribution inside a downloadable template/library is either allowed
       or clearly not what this catalog does (it serves rendered video, not the
       raw file).
6. [ ] No identifiable person, logo, trademark, or artwork is prominent, or the
       context is clearly non-endorsing.
7. [ ] `license.kind` chosen correctly: `cc0` or `cc_by` (the schema has no
       other stock kind). `cc_by` **must** carry the exact attribution string the
       licensor requires.
8. [ ] `license.url` set to the licence deed, not the asset page.
9. [ ] `license.commercial_use` is `true`.
10. [ ] The file was re-encoded/resized by us, and the sha256 in the manifest was
        computed from the committed bytes.
11. [ ] `python -m app.scripts.sync_asset_library` passes with 0 invalid.
12. [ ] The attribution the UI will show was reviewed for tone and accuracy.

Items 7 and 8 are enforced by the sync script's distribution gate; the rest are
human judgements. Nothing on this page bypasses that gate.

## Why nothing was downloaded

- No download route was authorised for this task, and bulk-downloading stock is
  exactly the kind of thing that produces unverifiable provenance.
- Pexels' terms are permissive but the "identifiable people / implied
  endorsement" clauses need a human eye per asset, which a script cannot supply.
- Pixabay could not be read at all (403), so any Pixabay file would have been an
  unlicensed guess.
- Shipping a stock file with an invented author or URL would be worse than
  shipping none: it would put a false claim in a customer-facing catalog.

The shipped pack is therefore **38 original assets, 0 stock, 0 pending in the
manifest**. Adding stock is a separate, reviewable change with this checklist as
its gate.
