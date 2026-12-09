---
name: Obsidian Ledger
colors:
  surface: '#131315'
  surface-dim: '#131315'
  surface-bright: '#39393b'
  surface-container-lowest: '#0e0e10'
  surface-container-low: '#1c1b1d'
  surface-container: '#201f21'
  surface-container-high: '#2a2a2c'
  surface-container-highest: '#353437'
  on-surface: '#e5e1e4'
  on-surface-variant: '#e4bebc'
  inverse-surface: '#e5e1e4'
  inverse-on-surface: '#313032'
  outline: '#ab8987'
  outline-variant: '#5b403f'
  surface-tint: '#ffb3b1'
  primary: '#ffb3b1'
  on-primary: '#680011'
  primary-container: '#ff535b'
  on-primary-container: '#5b000e'
  inverse-primary: '#bb152c'
  secondary: '#4cd7f6'
  on-secondary: '#003640'
  secondary-container: '#03b5d3'
  on-secondary-container: '#00424e'
  tertiary: '#4edea3'
  on-tertiary: '#003824'
  tertiary-container: '#00a572'
  on-tertiary-container: '#00311f'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#ffdad8'
  primary-fixed-dim: '#ffb3b1'
  on-primary-fixed: '#410007'
  on-primary-fixed-variant: '#92001c'
  secondary-fixed: '#acedff'
  secondary-fixed-dim: '#4cd7f6'
  on-secondary-fixed: '#001f26'
  on-secondary-fixed-variant: '#004e5c'
  tertiary-fixed: '#6ffbbe'
  tertiary-fixed-dim: '#4edea3'
  on-tertiary-fixed: '#002113'
  on-tertiary-fixed-variant: '#005236'
  background: '#131315'
  on-background: '#e5e1e4'
  surface-variant: '#353437'
typography:
  display-lg:
    fontFamily: Bricolage Grotesque
    fontSize: 40px
    fontWeight: '700'
    lineHeight: 48px
    letterSpacing: -0.03em
  display-lg-mobile:
    fontFamily: Bricolage Grotesque
    fontSize: 28px
    fontWeight: '700'
    lineHeight: 34px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Bricolage Grotesque
    fontSize: 28px
    fontWeight: '600'
    lineHeight: 36px
    letterSpacing: -0.02em
  headline-sm:
    fontFamily: Bricolage Grotesque
    fontSize: 20px
    fontWeight: '600'
    lineHeight: 28px
    letterSpacing: -0.015em
  title-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 16px
    fontWeight: '600'
    lineHeight: 24px
    letterSpacing: -0.01em
  body-lg:
    fontFamily: Plus Jakarta Sans
    fontSize: 15px
    fontWeight: '400'
    lineHeight: 22px
    letterSpacing: 0em
  body-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 13px
    fontWeight: '400'
    lineHeight: 18px
    letterSpacing: 0em
  body-sm:
    fontFamily: Plus Jakarta Sans
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 16px
    letterSpacing: 0.01em
  label-mono-lg:
    fontFamily: JetBrains Mono
    fontSize: 14px
    fontWeight: '500'
    lineHeight: 20px
    letterSpacing: -0.01em
  label-mono-md:
    fontFamily: JetBrains Mono
    fontSize: 12px
    fontWeight: '500'
    lineHeight: 16px
    letterSpacing: 0em
  label-mono-xs:
    fontFamily: JetBrains Mono
    fontSize: 10px
    fontWeight: '600'
    lineHeight: 14px
    letterSpacing: 0.04em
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
  margin-tablet: 1.5rem
  margin-desktop: 2rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 0.75rem
  space-lg: 1.25rem
  space-xl: 2rem
---

## Brand & Style

This design system targets enterprise finance engineers, CFOs, and operations leads orchestrating multi-tenant billing, compute credit allocations, and autonomous creator-economy reconciliations. The interface balances high-throughput data density with luminous, dark-surface polish. It delivers an operational aesthetic: authoritative, zero-latency, auditable, and structurally disciplined.

The aesthetic fuses **Modern Enterprise Functionalism** with **Luminous Obsidian Glass**. Surfaces emerge from deep obsidian space using precise tonal elevation and hairline strokes rather than diffusive blur. The primary brand accent—a high-energy crimson-coral flame—anchors mission-critical commitments, batch processing runs, and brand touchpoints, while strict semantic status tones isolate risk, clearing events, holds, and synchronization states across high-frequency tabular streams.

## Colors

The palette operates in strict dark mode by default. Deep structural values create layered depth without muddying contrast:

- **Canvas & Obsidian Base:** Canvas root `#0A0A0C`, panel layers `#0F1015`, card surfaces `#14151C`, and elevated floating layers `#1A1C26`.
- **Structural Dividers:** Hairline structural borders `#232530`, elevated luminous borders `#262A36`, and recessed micro-dividers `#1C1E26`.
- **Primary Kinetic Accent:** Crimson-coral `#E63946` (hover `#FF4D5E`, active `#D72E3C`), reserved strictly for root calls to action, committed batches, active ledger tabs, and primary state triggers.
- **Financial Semantic States:**
  - *Settled & Cleared Funds / Top-ups:* Emerald `#10B981` (micro-wash: `rgba(16, 185, 129, 0.08)`).
  - *Reserved / Generation Holds / Escrow:* Amber Gold `#F59E0B` (micro-wash: `rgba(245, 158, 11, 0.08)`).
  - *Failed / Reversals / Slashing / Alert:* Rose Red `#EF4444` (micro-wash: `rgba(239, 68, 68, 0.1)`).
  - *Reconciliation & Provider Sync (Polar/Stripe):* Cyan `#06B6D4` (micro-wash: `rgba(6, 182, 212, 0.08)`).
- **Text & Foreground Hierarchy:** Primary text `#F8FAFC`, secondary labels `#94A3B8`, muted metadata `#64748B`, disabled/watermark `#334155`.

## Typography

Typography establishes an uncompromising split between human-readable operational narratives and machine-verifiable numeric data.

- **Display & Section Headers:** Uses **Bricolage Grotesque** with tight negative tracking (`-0.02em` to `-0.03em`) for high-impact metric counters, studio drawer titles, and macro-financial ledger headers.
- **Interface & General Text:** Uses **Plus Jakarta Sans** for table column headers, form fields, filter bars, and contextual notes. Rendered at crisp sub-pixel antialiasing against dark surfaces.
- **Financial Figures, Timestamps, Hash IDs & Idempotency Keys:** Strictly powered by **JetBrains Mono** with tabular lining figures enabled (`font-variant-numeric: tabular-nums lining-nums`). All balances, delta calculations, gas fees, unit costs, and API payload hashes must align vertically without fractional character shifting.

## Layout & Spacing

The ledger studio implements a high-density, multi-pane fluid workspace optimized for high-resolution displays (1440px+) while retaining full vertical stacking down to mobile viewports.

- **Grid Architecture:** 12-column variable fluid grid anchored inside fixed max-width limits (1600px for panoramic monitoring, 1200px for ledger settlement drill-downs).
- **Density Tiering:** Data tables and audit logs leverage compact 36px–40px row heights with `space-sm` vertical cell padding and `space-md` horizontal cell padding to maximize informational throughput per viewport.
- **Screen Adaptations:**
  - *Desktop (≥1024px):* Three-column operational layout (fixed 240px utility navigation, flexible ledger table view, right-docked 440px audit reconciliation drawer).
  - *Tablet (768px – 1023px):* Utility navigation collapses to icon rail (64px), reconciliation drawer converts to a modal slide-over sheet covering 50% width.
  - *Mobile (<768px):* Single-column scroll stack. Data tables scroll horizontally with frozen primary identifiers (Transaction ID / Account). Drawers transition to full-screen modals.

## Elevation & Depth

Visual hierarchy uses luminous structural layering rather than diffuse blur-heavy drops:

- **Level 0 (Canvas Base):** Flat `#0A0A0C`. Host surface for primary grids, table shells, and outer gutters.
- **Level 1 (Card & Module Layer):** `#14151C` with a crisp 1px perimeter stroke of `#232530`. Inset drop shadow: `inset 0 1px 0 0 rgba(255, 255, 255, 0.04)`.
- **Level 2 (Hover & Selected Ledger State):** `#1A1C26` with accent stroke `#262A36`. Minimal ambient grounding shadow: `0 4px 16px -4px rgba(0, 0, 0, 0.6)`.
- **Level 3 (Slide-Over Audit Drawers & Dialogs):** `#0F1015` surface backed by a 1px border of `#262A36` and deep directional occlusion: `0 24px 48px -12px rgba(0, 0, 0, 0.85)`. Backing backdrop uses `rgba(10, 10, 12, 0.7)` with `backdrop-filter: blur(8px)`.
- **Status Luminescence:** Micro-sparklines and critical warnings emit soft directional glows (`0 0 12px rgba(230, 57, 70, 0.25)` or `0 0 12px rgba(16, 185, 129, 0.25)`) to isolate operational variances immediately.

## Shapes

The interface embraces a low-radius precision philosophy:

- Standard controls, cards, input frames, and ledger rows use a controlled **0.25rem (4px)** to **0.375rem (6px)** corner radius (`roundedness: 1`), reinforcing an architectural, professional-grade terminal experience.
- Badges, status pills, and idempotent tracking tags maintain strict capsule styling (`rounded-full`) to delineate metadata tags clearly from interactive structural cards and input fields.

## Components

### Buttons
- **Primary Flame:** Background `#E63946`, foreground `#FFFFFF`, font `Plus Jakarta Sans` 13px weight 600. Hover `#FF4D5E`, active `#D72E3C`. Subtle inset top bevel (`inset 0 1px 0 rgba(255,255,255,0.2)`).
- **Secondary Surface:** Background `#14151C`, border 1px `#262A36`, foreground `#F8FAFC`. Hover background `#1A1C26`, hover border `#333748`.
- **Ghost/Tertiary:** Background transparent, text `#94A3B8`. Hover text `#F8FAFC`, hover background `rgba(255, 255, 255, 0.04)`.
- **Destructive/Adjustment:** Background `rgba(239, 68, 68, 0.1)`, border 1px `rgba(239, 68, 68, 0.3)`, text `#EF4444`.

### Ledger Status Chips & Pills
- Pill layout: `padding: 2px 8px`, font `JetBrains Mono` 11px uppercase weight 600.
- **Cleared / Settled:** Background `rgba(16, 185, 129, 0.1)`, text `#10B981`, border 1px `rgba(16, 185, 129, 0.25)`.
- **Hold / Escrow:** Background `rgba(245, 158, 11, 0.1)`, text `#F59E0B`, border 1px `rgba(245, 158, 11, 0.25)`.
- **Reconciled / Polar Sync:** Background `rgba(6, 182, 212, 0.1)`, text `#06B6D4`, border 1px `rgba(6, 182, 212, 0.25)`.
- **Failed / Flagged:** Background `rgba(239, 68, 68, 0.12)`, text `#EF4444`, border 1px `rgba(239, 68, 68, 0.3)`.

### Financial Ledger Table
- Headers: 32px height, uppercase `JetBrains Mono` 10px weight 600, text `#64748B`, background `#0F1015`, bottom border 1px `#232530`.
- Rows: 40px height, background `#14151C`, bottom border 1px `#1C1E26`. Hover state `#1A1C26`.
- Numeric Cells: `JetBrains Mono` 13px tabular figures. Positive deltas prefixed with `+` in `#10B981`, debits in `#F8FAFC`, negative balances in `#EF4444`.
- Integrated micro-sparklines render within 18px height SVG viewports using 1.25px stroke without dot fill.

### Input Fields & Search Bars
- Background `#0F1015`, 1px border `#232530`, text `#F8FAFC`, placeholder `#475569`.
- Focus state: Border color `#E63946`, subtle glow `0 0 0 1px #E63946`, background `#14151C`.
- Filter inputs include embedded mono command badges (`⌘K`) in `#334155`.

### Slide-Over Audit Drawer
- Width 440px, pinned right, background `#0F1015`, left border 1px `#262A36`.
- Header houses monospace Idempotency Key with a 1-click clipboard copy target, settled timestamp, and verification hash.
- Drawer body contains broken-down fee schedules, raw Polar webhook logs rendered in dark mono blocks, and step-by-step state verification timelines.