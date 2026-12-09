---
name: VividGen Studio Engine
colors:
  surface: '#131314'
  surface-dim: '#131314'
  surface-bright: '#3a393a'
  surface-container-lowest: '#0e0e0f'
  surface-container-low: '#1c1b1c'
  surface-container: '#201f20'
  surface-container-high: '#2a2a2b'
  surface-container-highest: '#353436'
  on-surface: '#e5e2e3'
  on-surface-variant: '#e4bdbc'
  inverse-surface: '#e5e2e3'
  inverse-on-surface: '#313031'
  outline: '#ab8887'
  outline-variant: '#5b403f'
  surface-tint: '#ffb3b0'
  primary: '#ffb3b0'
  on-primary: '#680010'
  primary-container: '#ff5359'
  on-primary-container: '#5b000d'
  inverse-primary: '#bc112a'
  secondary: '#c6c6c8'
  on-secondary: '#2f3132'
  secondary-container: '#454749'
  on-secondary-container: '#b4b5b7'
  tertiary: '#c8c6c9'
  on-tertiary: '#303033'
  tertiary-container: '#919094'
  on-tertiary-container: '#29292c'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#ffdad8'
  primary-fixed-dim: '#ffb3b0'
  on-primary-fixed: '#410007'
  on-primary-fixed-variant: '#92001b'
  secondary-fixed: '#e2e2e4'
  secondary-fixed-dim: '#c6c6c8'
  on-secondary-fixed: '#1a1c1d'
  on-secondary-fixed-variant: '#454749'
  tertiary-fixed: '#e4e1e5'
  tertiary-fixed-dim: '#c8c6c9'
  on-tertiary-fixed: '#1b1b1e'
  on-tertiary-fixed-variant: '#47464a'
  background: '#131314'
  on-background: '#e5e2e3'
  surface-variant: '#353436'
typography:
  headline-xl:
    fontFamily: Geist
    fontSize: 40px
    fontWeight: '600'
    lineHeight: 48px
    letterSpacing: -0.03em
  headline-xl-mobile:
    fontFamily: Geist
    fontSize: 30px
    fontWeight: '600'
    lineHeight: 38px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Geist
    fontSize: 24px
    fontWeight: '500'
    lineHeight: 32px
    letterSpacing: -0.02em
  headline-md:
    fontFamily: Geist
    fontSize: 18px
    fontWeight: '500'
    lineHeight: 26px
    letterSpacing: -0.015em
  body-lg:
    fontFamily: Geist
    fontSize: 15px
    fontWeight: '400'
    lineHeight: 24px
    letterSpacing: -0.01em
  body-md:
    fontFamily: Geist
    fontSize: 13px
    fontWeight: '400'
    lineHeight: 20px
    letterSpacing: -0.005em
  body-sm:
    fontFamily: Geist
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 18px
    letterSpacing: 0em
  label-md:
    fontFamily: JetBrains Mono
    fontSize: 12px
    fontWeight: '500'
    lineHeight: 16px
    letterSpacing: 0.02em
  label-sm:
    fontFamily: JetBrains Mono
    fontSize: 11px
    fontWeight: '400'
    lineHeight: 14px
    letterSpacing: 0.04em
  label-xs:
    fontFamily: JetBrains Mono
    fontSize: 10px
    fontWeight: '500'
    lineHeight: 12px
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
  gutter-mobile: 0.75rem
  margin: 1.5rem
  margin-mobile: 1rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 0.75rem
  space-lg: 1.25rem
  space-xl: 2rem
---

## Brand & Style

The design system establishes a high-performance, dark-mode creative workspace tailored for technical creators, digital artists, and AI workflow operators. Drawing inspiration from modern generative media suites, the aesthetic combines precision minimalism with focused tactical tooling.

### Brand Personality & Emotional Profile
- **Focused & Unobtrusive:** The UI recedes entirely, functioning as an imperceptible frame around generative canvas outputs and real-time generation queues.
- **Instrumental Precision:** Evokes the tactile confidence of high-end hardware and precision workstation software rather than commercial software marketing.
- **Controlled Velocity:** Dynamic states, subtle active pulses, and disciplined telemetry signify computing power without visual friction.

### Visual Style Model
- **Atmospheric Charcoal Canvas:** Strict monochromatic discipline anchored in deep obsidian and graphite layers.
- **Ghost Structure:** Visual separation achieved primarily through whisper-quiet boundary lines (`1px`), eliminating heavy drop-shadows or bloated card surfaces.
- **Selective Radiant Accent:** High-voltage scarlet/red applied surgically to key states, generation triggers, and active rendering monitors.

## Colors

The palette is tuned for prolonged visual focus in low-light production environments, prioritizing high-fidelity contrast, deep optical depth, and razor-sharp accent hierarchies.

### Palette Architecture
- **Primary Canvas (`#0b0b0c`):** Foundational deep charcoal canvas providing absolute depth and zero chromatic glare.
- **Elevated Canvas (`#111113`):** Surface tier for contextual toolbars, inspector docks, and media cards.
- **Border & Structure (`#222225`):** Structural divider token used for hairline separation throughout grids, cell dividers, and interface panels.
- **Active Focus & Accent (`#eb3a46`):** Vibrant scarlet red reserved strictly for primary execution hooks (e.g., "Generate", "Render Selection"), critical alerts, and live compute states.
- **Primary Typography (`#f4f4f6`):** Luminous, low-strain optical white for titles, numerical readouts, and core values.
- **Secondary Typography (`#888890`):** Muted cool gray for spatial metadata, parameter keys, aspect ratios, and timeline markers.
- **Tertiary Surface Layer (`#18181b`):** Subtle hover, active switch backgrounds, and inset track sliders.

## Typography

Typography establishes systematic hierarchy with surgical discipline. We combine **Geist** for natural human readability across controls and headers with **JetBrains Mono** for technical telemetries, seed numbers, aspect ratios, model weights, and generation time indicators.

### Application Directives
- **Zero Decorative Display:** Never use decorative serif or high-contrast display weights. Keep headings functional and concise.
- **Monospaced Data Alignment:** Apply `label-*` tokens across all parametric sliders, timeline stamps, credit counters, and model parameter tags.
- **Strict Letter Spacing:** Tighter negative tracking (`-0.02em` to `-0.03em`) on larger headings ensures crisp, solid visual mass in dense desktop layouts.

## Layout & Spacing

The interface operates on a fixed-fluid hybrid structure engineered for professional desktop creation with responsive collapsing breakpoints for tablet and mobile supervision.

### Layout Geometry
- **Primary Grid:** 12-column adaptive workspace grid anchored by a collapsible 64px/240px utility sidebar and a dedicated parametric inspector dock.
- **Component Rhythms:** Internal layouts follow a 4px baseline sub-grid. Gap patterns maintain strict consistency: controls within groups use `space-xs` (4px) or `space-sm` (8px); independent modules span `space-md` (12px) to `space-lg` (20px).
- **Responsive Handling:**
  - **Desktop (≥ 1280px):** Multi-pane workflow. Generation output canvas occupies central region with persistent left navigation and right-docked settings inspector.
  - **Tablet (768px - 1279px):** Inspector transitions into a sliding sheet; navigation collapses to icon-rail mode.
  - **Mobile (< 768px):** Single-column stacked feed; prompts lock to bottom fixed action bar with touch-optimized sheets for model tuning.

## Elevation & Depth

Visual hierarchy abandons traditional drop shadows entirely in favor of an architectural "plane-stacking" philosophy governed by tonal shifts and micro-borders.

### Depth Implementation
- **Base Layer (Canvas):** Set to `#0b0b0c`. Host for generation background views, full-bleed preview spaces, and empty canvas stages.
- **Mid Layer (Panels & Docks):** Set to `#111113` with a continuous `1px solid #222225` boundary outline.
- **Top Layer (Modals & Toolbars):** Background `#141416` with dynamic `backdrop-filter: blur(12px)`.
- **Active State Highlights:** Outlines shift from `#222225` to `#35353a` on hover, and directly to `#eb3a46` when a control is engaged or focused.
- **Zero Soft Shadows:** No diffuse blur shadows (`box-shadow: none`). Spatial distinction relies solely on luminosity variance and boundary sharpness.

## Shapes

The interface implements a refined, low-radius shape profile (`roundedness: 1`), reinforcing a technical, instrument-grade persona while avoiding aggressive brutalist sharp edges.

### Radius Architecture
- **Micro Radius (2px - 4px):** Form fields, input steppers, technical badges, table row highlights, and toolbar icons.
- **Container Radius (8px):** Asset cards, model configuration tiles, modal sheets, and canvas viewport frames.
- **Nested Radii Rule:** Ensure any internal child element has a radius `4px` smaller than its surrounding parent boundary to maintain parallel visual spacing.

## Components

### Buttons
- **Primary Execution (Generate/Render):** Solid `#eb3a46` fill with crisp white text (`#ffffff`), `font-weight: 500`. Hover shifts to `#f04f5a`. Active scale tapers to `0.98`.
- **Secondary / Action:** Solid `#18181b` fill with `1px solid #222225`, white text. Transitions to border `#35353a` on hover.
- **Ghost / Tool Button:** Transparent background, icon color `#888890`. Hover yields `#111113` surface and `#f4f4f6` icon color.

### Form Inputs & Prompt Fields
- **Prompt Field:** Full-width deep canvas container (`#111113`) enclosed in `1px solid #222225`. Multi-line input with zero default focus rings; subtle transition to `border-color: #38383e` when active.
- **Parameter Steppers & Sliders:** Sleek horizontal 2px track in `#222225`, filled segment in `#eb3a46`, paired with an editable `JetBrains Mono` label value box.

### Chips & Parameter Tags
- Built with `space-xs` vertical padding and `space-sm` horizontal padding.
- Base style: `#111113` background, `1px solid #222225`, text in `JetBrains Mono` at `label-xs` scale.
- Selected style: `border-color: #eb3a46`, foreground `#f4f4f6`, with a micro 4px glowing scarlet status indicator dot.

### Media & Output Cards
- Enclosed with `1px solid #222225` and `#111113` background. Aspect ratios locked strictly (16:9, 1:1, 9:16).
- Overlay meta-controls (resolution, seeds, prompt copy) appear only on hover via instantaneous alpha transitions (`transition: opacity 120ms ease`).

### Data Tables & Generation Queues
- Dense row heights (40px) bordered by bottom hairlines (`#1c1c1f`).
- Monospaced numerical values right-aligned. Processing states indicated via a 2px micro progress bar pinned to the top border of the executing item.

### Checkboxes & Switch Toggles
- Custom micro-toggles: 16px height with 2px inset switch. Track uses `#222225` for inactive and `#eb3a46` for active. Checkboxes use sharp 2px radius bounds with clean crosshair checks.