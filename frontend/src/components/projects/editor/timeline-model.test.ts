import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_ASSET_LAYER_SECONDS,
  MAX_FADE_SECONDS,
  TimelineModelError,
  brandKitMusicLayer,
  buildFadeSchedule,
  catalogSfxLayer,
  clampAssetLayerTiming,
  clampAudioLayerTiming,
  clipOutputDuration,
  clipWindows,
  coerceAspectRatio,
  effectiveTransitionDuration,
  formatTimecode,
  insertAssetLayer,
  isRenderStale,
  latestLayerEnd,
  moveAssetLayer,
  nextRevision,
  normalizeTimeline,
  patchAssetLayer,
  previewTruncation,
  removeAssetLayer,
  renderStaleReasons,
  serializeTimeline,
  timelineDuration,
  timelineFromShots,
} from "./timeline-model.ts";
import type {
  EditorAssetLayerV2,
  EditorAudioLayerV2,
  EditorClipV2,
  EditorTimelineV2,
  RenderSummary,
} from "./types.ts";

function overlay(overrides: Partial<EditorAssetLayerV2> = {}): EditorAssetLayerV2 {
  return {
    id: "asset_1",
    assetId: "lib_badge_free",
    start: 0,
    duration: DEFAULT_ASSET_LAYER_SECONDS,
    position: "bottom_right",
    size: "md",
    opacity: 1,
    ...overrides,
  };
}

function audioLayer(
  overrides: Partial<EditorAudioLayerV2> = {},
): EditorAudioLayerV2 {
  return {
    id: "audio_1",
    name: "Track",
    assetId: "lib_sfx_whoosh_01",
    source: "library",
    start: 0,
    duration: 4,
    volume: 80,
    kind: "sfx",
    fadeIn: 0,
    fadeOut: 0,
    muted: false,
    ...overrides,
  };
}

function v1Document() {
  return {
    version: 1,
    clips: [
      {
        id: "clip_1",
        shotId: "shot_1",
        title: "Opening",
        prompt: "A wide shot",
        duration: 8,
        trimStart: 0.5,
        trimEnd: 0.5,
        transition: "dissolve",
        volume: 90,
        muted: false,
      },
    ],
    textLayers: [
      { id: "text_1", text: "Hello", start: 1, duration: 2, style: "title" },
    ],
    audioLayers: [
      {
        id: "audio_1",
        name: "Sting",
        assetId: "brandkit:kit_1:music",
        start: 0,
        duration: 6,
        volume: 80,
        kind: "music",
      },
    ],
    aspectRatio: "16:9",
    zoom: 1,
    selectedId: null,
  };
}

function clip(overrides: Partial<EditorClipV2> = {}): EditorClipV2 {
  return {
    id: "clip",
    shotId: "shot",
    title: "",
    prompt: "",
    duration: 5,
    trimStart: 0,
    trimEnd: 0,
    transition: "none",
    volume: 100,
    muted: false,
    ...overrides,
  };
}

function timeline(overrides: Partial<EditorTimelineV2> = {}): EditorTimelineV2 {
  return {
    version: 2,
    revision: 1,
    clips: [],
    textLayers: [],
    audioLayers: [],
    assetLayers: [],
    captions: { enabled: true },
    aspectRatio: "16:9",
    zoom: 1,
    selectedId: null,
    ...overrides,
  };
}

void test("v1 is upgraded to v2 without losing timing or layers", () => {
  const normalized = normalizeTimeline(v1Document());

  assert.equal(normalized.version, 2);
  assert.equal(normalized.revision, 0);
  assert.deepEqual(normalized.assetLayers, []);
  assert.equal(normalized.captions.enabled, true);
  assert.equal(normalized.clips[0]?.transition, "none");
  const firstClip = normalized.clips[0];
  assert.ok(firstClip);
  assert.equal(clipOutputDuration(firstClip), 7);
  assert.equal(normalized.textLayers[0]?.position, "top_center");
  assert.equal(normalized.textLayers[0]?.size, "md");
  assert.equal(normalized.audioLayers[0]?.source, "brand_kit");
});

void test("library audio ids are inferred as library sources", () => {
  const document = v1Document();
  document.audioLayers[0]!.assetId = "library:lib_sfx_whoosh_01";
  assert.equal(normalizeTimeline(document).audioLayers[0]?.source, "library");
});

void test("hard cuts sum trimmed durations", () => {
  const clips = [clip({ id: "a" }), clip({ id: "b" }), clip({ id: "c" })];

  assert.equal(timelineDuration({ clips }), 15);
  assert.deepEqual(buildFadeSchedule(clips).transitions, [
    { index: 0, duration: 0, offset: 5 },
    { index: 1, duration: 0, offset: 10 },
  ]);
});

void test("fade overlaps shorten the timeline and produce xfade offsets", () => {
  const clips = [
    clip({ id: "a", transition: "fade", transitionDuration: 0.5 }),
    clip({ id: "b", transition: "fade", transitionDuration: 0.5 }),
    clip({ id: "c" }),
  ];

  const schedule = buildFadeSchedule(clips);

  assert.equal(schedule.outputDuration, 14);
  assert.deepEqual(
    schedule.transitions.map((item) => item.offset),
    [4.5, 9],
  );
});

void test("a fade longer than 45% of a neighbour is clamped for preview", () => {
  const first = clip({
    id: "a",
    duration: 1,
    transition: "fade",
    transitionDuration: 0.5,
  });
  const second = clip({ id: "b", duration: 10 });

  assert.equal(effectiveTransitionDuration(first, second), 0.45);
  assert.equal(timelineDuration({ clips: [first, second] }), 10.55);
  assert.equal(MAX_FADE_SECONDS, 0.5);
});

void test("non-fade transitions never overlap", () => {
  const clips = [
    clip({ id: "a", transition: "none", transitionDuration: 0.5 }),
    clip({ id: "b" }),
  ];

  assert.equal(effectiveTransitionDuration(clips[0]!, clips[1]!), 0);
  assert.equal(timelineDuration({ clips }), 10);
});

void test("unknown versions and malformed clips fail with a path", () => {
  assert.throws(
    () => normalizeTimeline({ ...v1Document(), version: 3 }),
    (error: unknown) =>
      error instanceof TimelineModelError && error.path === "version",
  );

  const broken = v1Document();
  broken.clips[0]!.duration = Number.NaN;
  assert.throws(
    () => normalizeTimeline(broken),
    (error: unknown) =>
      error instanceof TimelineModelError && error.path === "clips.0.duration",
  );
});

void test("trimmed-to-zero clips are rejected", () => {
  assert.throws(
    () => clipOutputDuration(clip({ duration: 2, trimStart: 1, trimEnd: 1 })),
    TimelineModelError,
  );
});

void test("render staleness mirrors the server rules", () => {
  const master: RenderSummary = {
    purpose: "master",
    status: "completed",
    timeline_revision: 4,
    shot_versions: { shot_1: "gen_1" },
  };

  assert.deepEqual(renderStaleReasons(master, 4, { shot_1: "gen_1" }), []);
  assert.equal(isRenderStale(null, 4, { shot_1: "gen_1" }), true);
  assert.deepEqual(renderStaleReasons(master, 5, { shot_1: "gen_1" }), [
    "timeline_edited",
  ]);
  assert.deepEqual(renderStaleReasons(master, 4, { shot_1: "gen_2" }), [
    "shot_regenerated",
  ]);
  assert.deepEqual(renderStaleReasons(master, 5, { shot_1: "gen_2" }), [
    "timeline_edited",
    "shot_regenerated",
  ]);
});

void test("preview truncation is reported, never hidden", () => {
  assert.deepEqual(previewTruncation(121, 120), {
    truncated: true,
    duration: 120,
  });
  assert.deepEqual(previewTruncation(120, 120), {
    truncated: false,
    duration: 120,
  });
  assert.deepEqual(previewTruncation(45, 120), {
    truncated: false,
    duration: 45,
  });
});

void test("latest layer end includes audio, text, and asset layers", () => {
  const value = timeline({
    clips: [clip({ duration: 5 })],
    textLayers: [
      {
        id: "t",
        text: "Hi",
        start: 4,
        duration: 3,
        style: "title",
        position: "top_center",
        size: "md",
      },
    ],
    audioLayers: [
      {
        id: "a",
        name: "Bed",
        assetId: null,
        source: "upload",
        start: 0,
        duration: 12,
        volume: 80,
        kind: "music",
      },
    ],
  });

  assert.equal(latestLayerEnd(value), 12);
});

void test("revision increments only from a valid base", () => {
  assert.equal(nextRevision(0), 1);
  assert.equal(nextRevision(7), 8);
  assert.equal(nextRevision(-1), 1);
});

void test("serialization enforces the 500 KB server limit", () => {
  const document = v1Document();
  const base = document.clips[0]!;
  document.clips = Array.from({ length: 300 }, (_, index) => ({
    ...base,
    id: `clip_${index}`,
    shotId: `shot_${index}`,
    prompt: "x".repeat(2000),
  }));

  const normalized = normalizeTimeline(document);
  assert.throws(
    () => serializeTimeline(normalized),
    (error: unknown) =>
      error instanceof TimelineModelError && error.path === "timeline",
  );
});

void test("saved timeline JSON keeps clip order and trim points", () => {
  const document = timeline({
    clips: [
      clip({ id: "second", shotId: "shot_b", trimStart: 1, trimEnd: 0.5 }),
      clip({ id: "first", shotId: "shot_a", trimStart: 0.25, trimEnd: 1 }),
    ],
  });

  const restored = normalizeTimeline(JSON.parse(serializeTimeline(document)));
  assert.deepEqual(
    restored.clips.map(({ id, shotId, trimStart, trimEnd }) => ({
      id,
      shotId,
      trimStart,
      trimEnd,
    })),
    [
      { id: "second", shotId: "shot_b", trimStart: 1, trimEnd: 0.5 },
      { id: "first", shotId: "shot_a", trimStart: 0.25, trimEnd: 1 },
    ],
  );
});


void test("clip windows place fades on the output timeline", () => {
  const clips = [
    clip({ id: "a", duration: 5, transition: "fade", transitionDuration: 0.3 }),
    clip({ id: "b", duration: 5 }),
  ];

  assert.deepEqual(
    clipWindows(clips).map((window) => ({
      start: window.start,
      end: window.end,
      fadeIn: window.fadeIn,
      fadeOut: window.fadeOut,
    })),
    [
      { start: 0, end: 5, fadeIn: 0, fadeOut: 0.3 },
      { start: 4.7, end: 9.7, fadeIn: 0.3, fadeOut: 0 },
    ],
  );
});

void test("a generated project opens with its existing clips, not a blank timeline", () => {
  const shots = [
    {
      id: "shot_b",
      order_index: 1,
      status: "completed",
      prompt: "second",
      duration_seconds: 5,
      timeline_duration_seconds: 4,
      generation_id: "gen_b",
      scene_number: 2,
    },
    {
      id: "shot_a",
      order_index: 0,
      status: "completed",
      prompt: "first",
      duration_seconds: 8,
      timeline_duration_seconds: 6,
      generation_id: "gen_a",
      scene_number: 1,
    },
    {
      id: "shot_pending",
      order_index: 2,
      status: "pending",
      prompt: "not generated",
      duration_seconds: 5,
      generation_id: null,
    },
  ];

  const document = timelineFromShots(shots, { aspectRatio: "9:16" });

  assert.deepEqual(
    document.clips.map((entry) => entry.shotId),
    ["shot_a", "shot_b"],
  );
  assert.equal(document.aspectRatio, "9:16");
  assert.equal(document.clips[0]?.duration, 8);
  assert.equal(document.clips[0]?.trimEnd, 2);
  assert.equal(document.clips[0]?.generationId, "gen_a");
  assert.equal(document.clips[0]?.title, "Scene 1");
  assert.equal(document.clips[0]?.id, "clip-shot_a");
  assert.equal(document.selectedId, "clip-shot_a");
});

void test("an existing timeline keeps its authoring and only gains new generated shots", () => {
  const existing = timeline({
    revision: 3,
    clips: [
      clip({
        id: "authored",
        shotId: "shot_a",
        title: "My opener",
        duration: 6,
        trimStart: 1,
        transition: "fade",
        transitionDuration: 0.4,
      }),
    ],
    captions: { enabled: false },
    selectedId: "authored",
  });

  const document = timelineFromShots(
    [
      {
        id: "shot_a",
        order_index: 0,
        status: "completed",
        prompt: "first",
        duration_seconds: 8,
        generation_id: "gen_a",
      },
      {
        id: "shot_c",
        order_index: 1,
        status: "completed",
        prompt: "new",
        duration_seconds: 5,
        generation_id: "gen_c",
      },
    ],
    { existing },
  );

  assert.equal(document.revision, 3);
  assert.deepEqual(
    document.clips.map((entry) => entry.id),
    ["authored", "clip-shot_c"],
  );
  assert.equal(document.clips[0]?.title, "My opener");
  assert.equal(document.clips[0]?.trimStart, 1);
  assert.equal(document.clips[0]?.transitionDuration, 0.4);
  assert.equal(document.captions.enabled, false);
  assert.equal(document.selectedId, "authored");
});

void test("unknown aspect ratios fall back to 16:9 and timecodes stay readable", () => {
  assert.equal(coerceAspectRatio("4:5"), "4:5");
  assert.equal(coerceAspectRatio("21:9"), "16:9");
  assert.equal(coerceAspectRatio(null), "16:9");
  assert.equal(formatTimecode(0), "00:00");
  assert.equal(formatTimecode(65.9), "01:05");
  assert.equal(formatTimecode(Number.NaN), "00:00");
});

void test("an inserted overlay stays inside the video and keeps its defaults", () => {
  const inserted = insertAssetLayer([], overlay({ start: 4.2, duration: 5 }), 6);
  assert.equal(inserted.length, 1);
  assert.equal(inserted[0]?.start, 4.2);
  // 6 s video minus a 4.2 s start leaves only 1.8 s for the overlay.
  assert.equal(inserted[0]?.duration, 1.8);
  assert.equal(inserted[0]?.position, "bottom_right");
  assert.equal(inserted[0]?.size, "md");
  assert.equal(inserted[0]?.opacity, 1);

  const pastEnd = insertAssetLayer([], overlay({ start: 12 }), 6);
  assert.equal(pastEnd[0]?.start, 5.5);
  assert.equal(pastEnd[0]?.duration, 0.5);
});

void test("patching an overlay clamps timing and opacity without dropping the id", () => {
  const layers = [overlay()];
  const patched = patchAssetLayer(
    layers,
    "asset_1",
    { start: -3, duration: 99, opacity: 1.7, position: "top_left" },
    8,
  );
  assert.equal(patched[0]?.id, "asset_1");
  assert.equal(patched[0]?.start, 0);
  assert.equal(patched[0]?.duration, 8);
  assert.equal(patched[0]?.opacity, 1);
  assert.equal(patched[0]?.position, "top_left");
  assert.equal(patchAssetLayer(layers, "missing", { start: 1 }, 8)[0]?.start, 0);
});

void test("overlay removal and draw-order moves are honest and bounded", () => {
  const layers = [
    overlay({ id: "a" }),
    overlay({ id: "b" }),
    overlay({ id: "c" }),
  ];
  assert.deepEqual(
    removeAssetLayer(layers, "b").map((layer) => layer.id),
    ["a", "c"],
  );
  assert.deepEqual(
    moveAssetLayer(layers, "c", -1).map((layer) => layer.id),
    ["a", "c", "b"],
  );
  assert.deepEqual(
    moveAssetLayer(layers, "a", -1).map((layer) => layer.id),
    ["a", "b", "c"],
  );
  assert.deepEqual(
    moveAssetLayer(layers, "c", 1).map((layer) => layer.id),
    ["a", "b", "c"],
  );
});

void test("clamping keeps a zero-length video from producing a negative window", () => {
  const clamped = clampAssetLayerTiming(overlay({ start: 3, duration: 4 }), 0);
  assert.equal(clamped.start, 0);
  assert.equal(clamped.duration, 0.5);
});

void test("audio layers cannot start at or past the last video frame", () => {
  // `compose_audio_timeline` drops any track with start >= video_duration, so
  // allowing this through the number input made the track vanish on render.
  const pastEnd = clampAudioLayerTiming(audioLayer({ start: 30 }), 10);
  assert.equal(pastEnd.start, 9.9);
  assert.equal(pastEnd.duration, 4);

  const negative = clampAudioLayerTiming(audioLayer({ start: -3 }), 10);
  assert.equal(negative.start, 0);

  // No clips yet: the layer stays at zero rather than a negative start.
  const empty = clampAudioLayerTiming(audioLayer({ start: 5 }), 0);
  assert.equal(empty.start, 0);
});

void test("audio fade in and out can never exceed the layer duration", () => {
  // The backend validator rejects fadeIn + fadeOut > duration, which used to
  // fail the whole autosave after independent fade edits.
  const clamped = clampAudioLayerTiming(
    audioLayer({ duration: 2, fadeIn: 1.5, fadeOut: 1.5 }),
    20,
  );
  assert.equal(clamped.duration, 2);
  assert.equal(clamped.fadeIn, 1.5);
  assert.equal(clamped.fadeOut, 0.5);
  assert.ok((clamped.fadeIn ?? 0) + (clamped.fadeOut ?? 0) <= clamped.duration);

  const negative = clampAudioLayerTiming(
    audioLayer({ fadeIn: -2, fadeOut: -1 }),
    20,
  );
  assert.equal(negative.fadeIn, 0);
  assert.equal(negative.fadeOut, 0);
});

void test("audio clamping replaces non-finite edits instead of poisoning the document", () => {
  // Clearing a number input yields NaN; JSON.stringify writes null, which the
  // server rejects. Fall back to safe defaults rather than persisting NaN.
  const clamped = clampAudioLayerTiming(
    audioLayer({
      start: Number.NaN,
      duration: Number.NaN,
      volume: Number.NaN,
      fadeIn: Number.NaN,
      fadeOut: Number.NaN,
    }),
    12,
  );
  assert.equal(clamped.start, 0);
  assert.equal(clamped.duration, 0.1);
  assert.equal(clamped.volume, 80);
  assert.equal(clamped.fadeIn, 0);
  assert.equal(clamped.fadeOut, 0);
  assert.equal(clamped.duration <= 600, true);
});

void test("brand-kit music references the kit slot the backend validates", () => {
  const layer = brandKitMusicLayer(
    { id: "brand_abc", name: "Acme brand" },
    { id: "audio_1", playhead: 2, totalDuration: 10 },
  );
  // The backend accepts only `brandkit:{kitId}:music` and resolves the object
  // key from the owned kit, so the layer must carry exactly that reference.
  assert.equal(layer.assetId, "brandkit:brand_abc:music");
  assert.equal(layer.source, "brand_kit");
  assert.equal(layer.kind, "music");
  assert.equal(layer.id, "audio_1");
  assert.equal(layer.name, "Acme brand");
  assert.equal(layer.start, 2);
  assert.equal(layer.duration, 8);
  assert.equal(layer.volume, 80);
  assert.equal(layer.muted, false);
  // A brand-kit bed has no known length, so it loops rather than stopping
  // partway through the video.
  assert.equal(layer.loop, true);
});

void test("brand-kit music cannot start after the video ends", () => {
  const beyond = brandKitMusicLayer(
    { id: "k", name: "K" },
    { id: "audio_1", playhead: 30, totalDuration: 10 },
  );
  assert.equal(beyond.start, 9.9);
  assert.equal(beyond.duration, 0.1);

  const empty = brandKitMusicLayer(
    { id: "k", name: "K" },
    { id: "audio_2", playhead: -4, totalDuration: 0 },
  );
  assert.equal(empty.start, 0);
  assert.equal(empty.duration, 0.1);
});

void test("catalog sfx keeps its own length and references the manifest id", () => {
  const layer = catalogSfxLayer(
    { id: "lib_sfx_whoosh_01", title: "Whoosh", durationSeconds: 1.2 },
    { id: "audio_7", playhead: 3, totalDuration: 20 },
  );
  // A catalog sound is addressed by its stable asset id; the backend resolves
  // the object key from the manifest and re-checks entitlement at render time.
  assert.equal(layer.assetId, "lib_sfx_whoosh_01");
  assert.equal(layer.source, "library");
  assert.equal(layer.kind, "sfx");
  assert.equal(layer.name, "Whoosh");
  assert.equal(layer.start, 3);
  assert.equal(layer.duration, 1.2);
  assert.equal(layer.volume, 80);
  // Unlike brand-kit music, a one-shot effect must not loop for the whole video.
  assert.equal(layer.loop, false);
});

void test("catalog sfx is clipped to the remaining timeline and never inverts", () => {
  const clipped = catalogSfxLayer(
    { id: "lib_sfx_riser_03", title: "Riser", durationSeconds: 2 },
    { id: "audio_8", playhead: 9.5, totalDuration: 10 },
  );
  assert.equal(clipped.start, 9.5);
  assert.equal(clipped.duration, 0.5);

  const pastTheEnd = catalogSfxLayer(
    { id: "lib_sfx_riser_03", title: "Riser", durationSeconds: 2 },
    { id: "audio_9", playhead: 30, totalDuration: 10 },
  );
  assert.equal(pastTheEnd.start, 9.9);
  assert.equal(pastTheEnd.duration, 0.1);

  // A manifest entry without a duration cannot produce a zero-length layer.
  const unknownLength = catalogSfxLayer(
    { id: "lib_sfx_pop_04", title: "Pop", durationSeconds: null },
    { id: "audio_10", playhead: 1, totalDuration: 10 },
  );
  assert.equal(unknownLength.duration, 5);
});
