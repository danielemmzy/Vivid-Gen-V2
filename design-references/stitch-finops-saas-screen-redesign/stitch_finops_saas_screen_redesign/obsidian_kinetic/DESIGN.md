---
name: Obsidian Kinetic
colors:
  surface: '#131315'
  surface-dim: '#131315'
  surface-bright: '#39393b'
  surface-container-lowest: '#0e0e10'
  surface-container-low: '#1b1b1d'
  surface-container: '#201f21'
  surface-container-high: '#2a2a2c'
  surface-container-highest: '#353437'
  on-surface: '#e5e1e4'
  on-surface-variant: '#e3bdbf'
  inverse-surface: '#e5e1e4'
  inverse-on-surface: '#303032'
  outline: '#aa888a'
  outline-variant: '#5b4041'
  surface-tint: '#ffb2b7'
  primary: '#ffb2b7'
  on-primary: '#67001b'
  primary-container: '#ff516a'
  on-primary-container: '#5b0017'
  inverse-primary: '#bc0b3b'
  secondary: '#ffb3b1'
  on-secondary: '#680011'
  secondary-container: '#ad0224'
  on-secondary-container: '#ffb8b5'
  tertiary: '#64dca0'
  on-tertiary: '#003822'
  tertiary-container: '#1fa46d'
  on-tertiary-container: '#00311d'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#ffdadb'
  primary-fixed-dim: '#ffb2b7'
  on-primary-fixed: '#40000d'
  on-primary-fixed-variant: '#92002a'
  secondary-fixed: '#ffdad8'
  secondary-fixed-dim: '#ffb3b1'
  on-secondary-fixed: '#410007'
  on-secondary-fixed-variant: '#92001c'
  tertiary-fixed: '#82f9ba'
  tertiary-fixed-dim: '#64dca0'
  on-tertiary-fixed: '#002112'
  on-tertiary-fixed-variant: '#005233'
  background: '#131315'
  on-background: '#e5e1e4'
  surface-variant: '#353437'
typography:
  display-hero:
    fontFamily: Geist
    fontSize: 48px
    fontWeight: '600'
    lineHeight: 52px
    letterSpacing: -0.03em
  display-hero-mobile:
    fontFamily: Geist
    fontSize: 32px
    fontWeight: '600'
    lineHeight: 38px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Geist
    fontSize: 32px
    fontWeight: '500'
    lineHeight: 38px
    letterSpacing: -0.02em
  headline-lg-mobile:
    fontFamily: Geist
    fontSize: 24px
    fontWeight: '500'
    lineHeight: 30px
    letterSpacing: -0.015em
  headline-md:
    fontFamily: Geist
    fontSize: 20px
    fontWeight: '500'
    lineHeight: 26px
    letterSpacing: -0.01em
  headline-sm:
    fontFamily: Geist
    fontSize: 16px
    fontWeight: '500'
    lineHeight: 22px
    letterSpacing: -0.005em
  body-lg:
    fontFamily: Geist
    fontSize: 15px
    fontWeight: '400'
    lineHeight: 24px
    letterSpacing: -0.005em
  body-md:
    fontFamily: Geist
    fontSize: 13px
    fontWeight: '400'
    lineHeight: 20px
    letterSpacing: 0em
  body-sm:
    fontFamily: Geist
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 18px
    letterSpacing: 0em
  label-mono:
    fontFamily: Space Mono
    fontSize: 11px
    fontWeight: '400'
    lineHeight: 16px
    letterSpacing: 0.04em
  label-mono-bold:
    fontFamily: Space Mono
    fontSize: 11px
    fontWeight: '700'
    lineHeight: 16px
    letterSpacing: 0.06em
rounded:
  sm: 0.125rem
  DEFAULT: 0.25rem
  md: 0.375rem
  lg: 0.5rem
  xl: 0.75rem
  full: 9999px
spacing:
  gutter: 1rem
  gutter-desktop: 1.5rem
  margin: 1rem
  margin-desktop: 2rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 0.75rem
  space-lg: 1.25rem
  space-xl: 2rem
---

## Brand & Style

This design system embodies the razor-sharp precision, quiet confidence, and cinematic focus of an advanced generative AI creation studio. Built for professional filmmakers, art directors, 3D artists, and creative technologists, the interface functions like a state-of-the-art grading monitor: it recedes completely into the dark room to place generated media front and center.

### Visual Style
- **Aesthetic Movement:** High-tech minimalism fused with cinematic studio tooling.
- **Atmosphere:** Dark, controlled, silent, and surgically precise.
- **Core Philosophy:** Content-first utility over ornamental skeuomorphism. Chrome and interface furniture exist purely to stage visual output, timeline states, and generation parameters with microscopic clarity.
- **Negative Space:** Expansive pitch-black planes juxtaposed against razor-thin hairline boundaries and precise typographic telemetry.

## Colors

The palette is rooted in absolute depth, relying on a triple-layer black architecture punctuated by surgical coral-red highlights.

### Background Architectures
- **Base Canvas (`#0b0b0c`):** Deep abyssal ground for outer wrappers, empty states, and primary canvas viewports.
- **Surface Elevation 1 (`#121214`):** Secondary canvas, inspector sidebars, and master docks.
- **Surface Elevation 2 (`#18181b`):** Modal surfaces, cards, control groups, and contextual floating menus.
- **Hairline Dividers & Outlines (`#222225`, `#27272a`):** Sub-pixel border trims ensuring zero light bleeding across distinct tools.

### Typography & Content Tone
- **Primary Text (`#f4f4f5`):** Pure contrast for parameter titles, primary actions, and dynamic values.
- **Secondary Text (`#9ca3af`):** Balanced neutral tone for metadata, subheaders, and breadcrumbs.
- **Muted / Utility Text (`#71717a`):** For shortcut keys, disabled attributes, and inactive timestamps.

### Kinetic Accents
- **Key Action / Dynamic State (`#f43f5e`):** Reserved exclusively for generation triggers, active recording indicators, keyframe ticks, and active badges.
- **High-Intensity Accent (`#e63946`):** Secondary alert, destructive actions, and active render states.

## Typography

Typography prioritizes high-speed comprehension and technical elegance. The layout pairs **Geist** for crisp UI control surfaces and neutral editorial structure with **Space Mono** for telemetry, frame numbers, token counters, and prompt dimensions.

### Hierarchy & Rules
- Headings avoid excessive weight; maximum weight is capped at 600 to preserve lightness.
- Parameter values, aspect ratios (`16:9`, `2.39:1`), seed codes, and timestamps must always use `label-mono` in uppercase.
- Punctuation and tracking are tight on headers (`-0.02em` to `-0.03em`) to deliver modern studio polish without sprawling letterforms.

## Layout & Spacing

A disciplined studio layout configured around modular workbenches and cinematic canvas areas.

### Workspace Construction
- **Desktop (>= 1280px):** Dynamic split-pane environment with a fixed, collapsible 280px left inspector, fluid central viewport (`min-width: 600px`), and modular docked tools. Gutters set to `1.5rem` (`gutter-desktop`).
- **Tablet (768px - 1279px):** Inspector transitions into an off-canvas drawer; central canvas expands to full width with floating quick-action toolbars.
- **Mobile (< 768px):** Single-column stacked workflow. Workspace parameters transform into a bottom sliding sheet, maximizing screen real estate for viewport previews.

### Spacing Rhythm
- Density is high within parameter clusters (`space-xs` to `space-sm` between label and input).
- Breathing room is preserved between workspace containers and canvas panels (`space-lg` to `space-xl`).
- Grid components align strictly to baseline 4px intervals.

## Elevation & Depth

Depth is established strictly through tonal layering and razor-sharp perimeter lines, avoiding muddy drop shadows or heavy blur stacks.

### Structural Depth Principles
- **Plane Stacking:** The interface achieves Z-axis hierarchy via dark-tier step-ups:
  - Base level: `#0b0b0c`
  - Tool panels & rails: `#121214`
  - Overlay floating palettes: `#18181b`
- **Low-Contrast Hairline Outlines:** All panel boundaries and active zones use 1px crisp borders (`#222225`). Active, selected, or focused modules transition their perimeter to `#27272a` or primary coral `#f43f5e`.
- **Specular Ambient Glow (Action States Only):** When a generation or key interaction is firing, the primary button or indicator projects a tight, ultra-subtle chromatic aura: `box-shadow: 0 0 16px -2px rgba(244, 63, 94, 0.25)`.
- **Drop Shadows:** Shadows are banned on static layout containers and reserved solely for high-priority floating overlays: `box-shadow: 0 12px 32px -4px rgba(0, 0, 0, 0.8)`.

## Shapes

The interface embraces a disciplined architectural geometry. Edges are softly clipped to avoid clinical harshness while rejecting consumer-app roundness.

### Curvature Tokens
- **Micro Elements (Inputs, Pills, Action Nodes):** `0.25rem` (`roundedness: 1`).
- **Cards & Canvas Panels:** `rounded-lg` (`0.5rem`).
- **Modal Dialogs & Context Shelves:** `rounded-xl` (`0.75rem`).
- **Strict Exception:** Status dot badges and playback scrubber beads maintain 100% roundness (circular).

## Components

### Buttons
- **Primary Studio Action (e.g., "Generate", "Render"):** Solid background `#f43f5e`, text `#ffffff`, font `Geist` medium, 12px horizontal padding, 36px height, `roundedness: 1`. Subtle specular aura on hover.
- **Secondary Action:** Surface `#18181b`, hairline border `#27272a`, text `#f4f4f5`. Hover state elevates background to `#222225`.
- **Ghost Utility:** Borderless, text `#9ca3af`, hover text `#f4f4f5` with background `#18181b`.

### Chips & Badges
- **Model / Engine Badges (e.g., "SDXL", "GEN-2", "4K"):** Background `#121214`, 1px border `#222225`, text `#9ca3af`, font `Space Mono` 10px uppercase.
- **Active Filter / Mode Chips:** Active state features border `#f43f5e` with text `#f43f5e` and 10% accent opacity fill.

### Generation Cards & Studio Assets
- Clean rectangular canvases with 1px `#222225` outline and `#121214` background.
- Zero redundant metadata lines. Asset cards show only the media preview, with resolution and duration chips appearing exclusively on hover as overlay pills.
- Hover reveals a discreet top-right quick-action menu (Download, Fork, Extend).

### Text Inputs & Prompt Fields
- Dark well background `#0b0b0c` encased in 1px `#222225` border.
- Text `#f4f4f5`, placeholder text `#71717a`.
- Focus shifts border directly to `#f43f5e` with zero external rings or thick outlines.
- Integrated token/character counter aligned bottom-right using `Space Mono` 11px `#71717a`.

### Sliders & Scrubbers
- Rail: 2px height, color `#222225`. Active fill: `#f43f5e`.
- Thumb: 10px diameter circle, solid `#f4f4f5`, no shadow.

### Selection Controls (Checkboxes & Radios)
- Checkboxes: 14x14px square, `roundedness: 1`, border 1px `#27272a`, background `#0b0b0c`. Checked state fills with `#f43f5e` and a white check icon.
- Radio buttons: 14x14px circle, active state displays centered 6px `#f43f5e` pip.