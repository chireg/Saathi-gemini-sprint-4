# Saathi Design System — Unified Web & Android Specification

Concept 4: **Ambient Voice Stage** — warm **Daylight Mist (Light)** & **Nocturnal Mist (Dark)** sage-teal palette, frosted glass surfaces, restrained radii, 48px/48dp+ touch targets, 100–200% font scaling, and strict reduced-motion compliance.

> **Color Guardrail:** Zero generic purple gradients (`#7c3aed`, `#8b5cf6`, `#6366f1`, etc.). Warm amber is reserved strictly for active guidance highlight cues and attention states.

---

## 1. Color & Contrast Roles (WCAG 2.2 AA+)

| Role | Light (Daylight Mist) | Dark (Nocturnal Mist) | Web Token | Android Token | Usage |
| --- | --- | --- | --- | --- | --- |
| Stage Background | `#F4F9F8` | `#0B1212` | `--bg` | `@color/token_bg` | Ambient stage root canvas |
| Stage Mid / Warm Mist | `#FAF7F1` | `#101716` | `--bg-b` | `@color/token_stage_mid` | Subtle warm gradient midpoint |
| Stage End | `#EFF5F4` | `#0D1515` | `--bg-c` | `@color/token_stage_end` | Gradient tail |
| Surface (Frosted) | `rgba(255,255,255,0.78)` | `rgba(22,32,31,0.74)` | `--surface` | `@color/token_sheet_bg` | Glass cards & sheets |
| Surface Solid | `#FFFFFF` | `#16201F` | `--surface-solid` | `@color/token_surface` | Inputs, modals, solid cards |
| Surface Muted | `rgba(235,243,241,0.72)` | `rgba(31,44,42,0.74)` | `--surface-muted` | `@color/token_surface_variant` | Segmented tracks, subtle wells |
| Primary Accent | `#0E5A58` | `#66C7BF` | `--primary` | `@color/token_primary` | Primary CTAs, active controls, filled tracks |
| Primary Hover / Pressed | `#09403F` | `#82D6CF` (web) / `#4FB2AA` (and) | `--primary-hover` | `@color/token_primary_pressed` | Hover & press feedback |
| On Primary | `#FFFFFF` | `#091816` | `--primary-text` | `@color/token_on_primary` | High-contrast label on primary fills |
| Primary Soft / Tonal | `rgba(14,90,88,0.10)` | `rgba(102,199,191,0.14)` | `--primary-soft` | `@color/token_primary_container` | Tonal buttons, value pills |
| Highlight Amber | `#D97706` | `#F5B041` | `--amber` | `@color/token_highlight_amber` | Active screen highlight rings & warnings |
| Amber Soft | `rgba(254,243,199,0.88)` | `rgba(68,48,16,0.78)` | `--amber-soft` | `@color/token_amber_container` | Warning/attention badge fill |
| Danger / Destructive | `#B42318` | `#F97066` | `--danger` | `@color/token_error` | Destructive actions & errors |
| Success | `#0F6B46` | `#6CE9A6` | `--success` | `@color/token_success` | Confirmed states |
| Privacy Shield | `#24364E` | `#93C5FD` | `--privacy` | `@color/token_privacy` | Privacy pause & sensitive-app banners |
| Ink Primary | `#142221` | `#F2F5F4` | `--text` | `@color/token_ink_primary` | Headings & primary copy (≥ 14:1 contrast) |
| Ink Muted / Secondary | `#4A5D5B` | `#A9B8B4` | `--text-muted` | `@color/token_ink_secondary` | Body & helper copy (≥ 6.5:1 contrast) |
| Ink Subtle / Tertiary | `#566B69` | `#8FA19C` | `--text-subtle` | `@color/token_ink_tertiary` | Placeholders & captions (≥ 4.6:1 contrast) |
| Border / Hairline | `rgba(14,90,88,0.14)` | `rgba(255,255,255,0.10)` | `--border` | `@color/token_outline` | Crisp 1px/1dp dividers |
| Border Strong | `rgba(14,90,88,0.24)` | `rgba(255,255,255,0.18)` | `--border-strong` | `@color/token_outline_strong` | Input & secondary button outlines |
| Focus Ring | `#0E5A58` | `#66C7BF` | `--focus-ring` | `@color/token_focus_ring` | Keyboard focus outlines (2px / 2dp) |

### Interactive State Tokens

| State Token | Light | Dark | Android Counterpart |
| --- | --- | --- | --- |
| `--surface-hover` | `rgba(14,90,88,0.05)` | `rgba(102,199,191,0.08)` | `@color/token_surface_hover` |
| `--surface-active` | `rgba(14,90,88,0.10)` | `rgba(102,199,191,0.15)` | `@color/token_surface_active` |
| `--border-hover` | `rgba(14,90,88,0.30)` | `rgba(102,199,191,0.36)` | `@color/token_outline_strong` |
| `--primary-tonal-hover` | `rgba(14,90,88,0.16)` | `rgba(102,199,191,0.22)` | `@color/token_ripple` |
| `--disabled-bg` | `rgba(20,34,33,0.08)` | `rgba(242,245,244,0.08)` | `@color/token_disabled_bg` |
| `--disabled-fg` | `#5C6F6D` | `#839692` | `@color/token_disabled_ink` |
| `--slider-track` | `rgba(14,90,88,0.16)` | `rgba(242,245,244,0.18)` | `@color/token_slider_track` |
| `--slider-tick` | `rgba(14,90,88,0.40)` | `rgba(242,245,244,0.42)` | `@color/token_slider_tick` |

---

## 2. Spacing Grid (4px / 8px Base)

| Step | Size | Web Token | Android Dimen | Typical Usage |
| --- | --- | --- | --- | --- |
| 1 | `4px` / `4dp` | `--space-1` | `@dimen/space_1` | Tight icon/text micro-gap |
| 2 | `8px` / `8dp` | `--space-2` | `@dimen/space_2` | Inline control & label spacing |
| 3 | `12px` / `12dp` | `--space-3` | `@dimen/space_3` | Compact row padding, pill gaps |
| 4 | `16px` / `16dp` | `--space-4` | `@dimen/space_4` | Standard element & form spacing |
| 5 | `20px` / `20dp` | `--space-5` | `@dimen/space_5` | Card padding (`md`), phone gutter |
| 6 | `24px` / `24dp` | `--space-6` | `@dimen/space_6` | Major section & dialog padding |
| 7 | `28px` / `28dp` | `--space-7` | — | Intermediate vertical rhythm |
| 8 | `32px` / `32dp` | `--space-8` | `@dimen/space_8` | Large section breaks, tablet gutter |
| 9 | `36px` / `36dp` | `--space-9` | — | Compact badge/action clearances |
| 10 | `40px` / `40dp` | `--space-10` | `@dimen/space_10` | Stage header/footer breathing room |
| 11 | `44px` / `44dp` | `--space-11` | — | Minimum visual height (expanded to 48px hit) |
| 12 | `48px` / `48dp` | `--space-12` | `@dimen/space_12` | Minimum accessibility touch target |

### Unified Container Widths (Web)
- `--container-sm`: `680px` (Settings, single-column forms, dialogs)
- `--container-md`: `960px` (Language & Voice, two-column panels)
- `--container-lg`: `1160px` (Full dashboard / desktop stage)

---

## 3. Restrained Unified Radii

Both platforms share an identical restrained corner scale to eliminate bloated nesting:

| Token | Value | Web | Android | Components |
| --- | --- | --- | --- | --- |
| Small | `8px` / `8dp` | `--radius-sm` | `@dimen/radius_sm` | `sm` buttons, segmented items, tooltips, skeletons |
| Medium | `12px` / `12dp` | `--radius-md` | `@dimen/radius_md` | `md` buttons, inputs, selects, toasts, list rows |
| Large | `16px` / `16dp` | `--radius-lg` | `@dimen/radius_lg` | Standard cards, `lg` buttons |
| X-Large | `24px` / `24dp` | `--radius-xl` | `@dimen/radius_xl` | Elevated hero cards, dialogs, bottom sheets |
| Pill | `999px` / `999dp` | `--radius-pill` | `@dimen/radius_pill` | Switches, slider tracks/thumbs, value pills, badges |

---

## 4. Typography & Numeric Alignment

- **Web Stack:** `-apple-system, BlinkMacSystemFont, "Noto Sans", "Noto Sans Telugu", "Noto Sans Devanagari", system-ui, "Segoe UI", sans-serif` (Urdu: `"Noto Nastaliq Urdu"`).
- **Dynamic Scaling:** Web supports `data-font-scale="100" | "150" | "200"` multiplying `--fs-xs` (`0.75rem`) through `--fs-hero` (`2.125rem`). Android uses `sp` units exclusively (`@dimen/text_display` 32sp .. `@dimen/text_label_md` 13sp).
- **Tabular Numerals:** All numeric readouts (slider pills, progress percentages, timers, tab badges) **must** use `tabular-nums` (`--font-numeric: tabular-nums` / `.tabular-nums` on Web; `android:fontFeatureSettings="tnum"` on Android) to prevent horizontal layout jitter while values update.

---

## 5. Slider Geometry (Web `Slider` ↔ Android `SaathiSliderView`)

| Dimension | Value | Web Token | Purpose |
| --- | --- | --- | --- |
| Track height | `6px` / `6dp` | `--slider-track-h` | Balanced, calm visual rail |
| Thumb diameter | `22px` / `22dp` | `--slider-thumb-size` | Tactile grip with 2.5px primary ring |
| Touch hit height | `48px` / `48dp` | `--slider-hit-h` | WCAG 2.2 AA+ touch target |
| Interaction halo | `38px` / `38dp` | `--slider-halo-size` | Hover / focus / drag feedback halo |

**Behavior parity:**
- Filled active track uses `--primary` (`@color/token_primary`).
- Optional preset detents render tick marks on the rail (e.g., `0.75×`, `1.0×`, `1.3×` for speech rate); on Web, labeled detents also render quick-jump pill buttons below the rail.
- Live value readout uses `tabular-nums` in a soft tonal pill (`inline`, `floating`, `both`, or `none`).
- Keyboard & TalkBack: `ArrowLeft/Right/Up/Down` step ±1, `PageUp/Down` step ±5, `Home/End` jump to min/max; `role="slider"` with `aria-valuemin/max/now/valuetext`.
- Separate live change (`onChange` / `onValueChange`) and commit (`onChangeEnd` / `onValueChangeFinished`) callbacks prevent audio preview stutter during drags.

---

## 6. Motion & Reduced Motion

- Standard easing: `cubic-bezier(0.2, 0, 0, 1)` (`--ease-standard`).
- Emphasized easing: `cubic-bezier(0.22, 1, 0.36, 1)` (`--ease-emphasized`).
- Durations: fast `140ms`, base `240ms`, slow `400ms`.
- Both `@media (prefers-reduced-motion: reduce)` and explicit `[data-reduced-motion="true"]` collapse animation and transition durations to `0.01ms`. Android honors `setReducedMotion(true)`.

---

## 7. Web Primitives (`web/src/components/ui/`)

Import any primitive from `src/components/ui` — `index.ts` automatically loads `ui.css` (all classes prefixed `s-` to avoid colliding with legacy `styles.css`).

| Component | Key Variants / Props | Accessibility |
| --- | --- | --- |
| `Button` | `primary \| secondary \| tertiary \| tonal \| destructive`; sizes `sm \| md \| lg`; `loading`, `leftIcon`, `rightIcon`, `fullWidth` | `aria-busy` when loading; `≥48px` hit area (`sm` expands vertically via `::after`) |
| `Slider` | `value`, `onChange`, `onChangeEnd`, `min`, `max`, `step`, `detents`, `formatValue`, `valueDisplay`, `disabled` | `role="slider"`, pointer capture + Arrow/Page/Home/End keys, `aria-valuetext` |
| `Switch` | `checked`, `onChange`, `label`, `description`, `disabled` | `role="switch"`, `aria-checked`, 56×32 track with 48px vertical hit area |
| `Checkbox` | `checked`, `onChange`, `indeterminate`, `label`, `description`, `disabled` | Native checkbox + SVG check/minus icon, `≥48px` row |
| `RadioGroup` | `options`, `value`, `onChange`, `orientation`, `label`, `disabled` | `role="radiogroup"`, arrow-key cycling skipping disabled options |
| `SegmentedControl` | `options`, `value`, `onChange`, `ariaLabel`, `size`, `fullWidth` | `role="group"` + `aria-pressed`, `flex-wrap` safe at 200% scale & 360px |
| `Input` | `label`, `helperText`, `error`, `search`, `leftIcon`, `rightSlot`, `clearable`, `onClear` | `min-height: 48px`, `aria-invalid`, `aria-describedby` |
| `Select` | `label`, `helperText`, `error`, `options` or `children` | Custom trailing chevron, `min-height: 48px`, `aria-invalid` |
| `Card` | `default \| elevated \| glass \| privacy \| subtle`; `padding`, `radius` (`lg`/`xl`), `interactive` | Standardized 16px/24px radii & 1px hairlines |
| `Tabs` | `items`, `value`, `onChange`, `ariaLabel`, `variant` (`underline \| pill`) | `role="tablist"`/`tab`/`tabpanel`, roving `tabIndex`, Arrow/Home/End keys |
| `Tooltip` | `content`, `placement` (`top \| bottom`), `delayMs` | `role="tooltip"` linked via `aria-describedby`, hover + focus + ESC |
| `Dialog` | `open`, `onClose`, `title`, `description`, `footer`, `size`, `closeOnBackdrop`, `closeOnEsc` | Portal, `aria-modal="true"`, focus trap, ESC close, focus restoration |
| `Toast` | `tone` (`info \| success \| warning \| error`), `title`, `message`, `action`, `onDismiss` | Non-blocking banner with `aria-live="polite"` by default |
| `ProgressBar`, `Spinner`, `Skeleton` | `value`, `max`, `label`, `showValue`, `tone`, `size`, `indeterminate` | `role="progressbar"` / `role="status"`, `tabular-nums` percentage, shimmer respects reduced motion |

### Component State Matrix
All interactive primitives define clear visual states in both Daylight Mist and Nocturnal Mist:
1. **Default** — Crisp contrast surface + 1px hairline or solid accent fill.
2. **Hover** — Subtle tonal wash (`--surface-hover` / `--primary-tonal-hover`) and `--border-hover`.
3. **Focus-visible** — 2px solid `--focus-ring` outline + 4px soft `--focus-ring-halo`.
4. **Active / Pressed** — Deepened fill (`--surface-active` / `--primary-hover`) or subtle `scale(0.985)`.
5. **Disabled** — Muted `--disabled-bg` and `--disabled-fg` (`cursor: not-allowed`, no hover/press transform).
6. **Error** — `--danger` border + `--danger-text` alert copy (`role="alert"`).
