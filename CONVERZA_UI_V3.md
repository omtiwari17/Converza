# Converza: UI v3 (human look + real desktop layout)

> Give this file to the agent **last**. It **overrides** `CONVERZA_UI_SPEC.md` and `CONVERZA_UI_POLISH.md` wherever they conflict. Two problems are being fixed:
> 1. The site looks "AI-generated": blue-to-violet gradients, glow, gradient text, glassy navy, pills everywhere, confetti.
> 2. On desktop, the content is a 640px strip with huge blank gutters left and right.

---

## 0. What to REMOVE (delete from CSS and templates)

| Remove | Why |
|---|---|
| Every `linear-gradient` used as a brand color (buttons, logo, title, chips, progress fill, icon circles) | The most recognizable "AI look" |
| Blue and violet accent (`#38bdf8`, `#818cf8`) | Same |
| Radial background glows, `box-shadow` glows, success glow, card inner glow | Same |
| `grad-text` gradient title | Same |
| Confetti, floating format chips, pulsing upload circle | Decoration with no function |
| Pill-shaped everything (`border-radius: 999px`) | Too soft and generic |
| Playful AI-style copy ("Fresh off the press", "Crunching frames...") | Replace with plain copy (section 7) |
| The 640px max width on desktop | Causes the blank sides |

**Keep from the polish spec:** real thumbnails, the `[PDF] → [JPG]` flow header (restyled flat), real ffmpeg percentage, savings badge, tab-title progress, session counter, Info sheet "Running on this phone", haptic on done, reduced-motion rules, performance budget.

---

## 1. New identity: "workshop tool"

Flat, warm, tactile. Looks like a well-made utility, not a generated landing page.

- **Flat solid colors only.** No gradients, no blur, no glow.
- **Visible 2px borders** and **hard offset shadows** (no blur) on cards and buttons.
- **Small radii:** cards 10px, buttons 8px, chips 6px, badges 4px.
- **One solid accent: burnt orange.** Everything else is warm neutral.
- **Monospace** for file extensions, sizes and timers; **one characterful heading font**.

### 1.1 Color tokens

| Token | Light (default if system is light) | Dark |
|---|---|---|
| `--bg` page | `#f4f1ea` | `#161513` |
| `--surface` card | `#fffdf8` | `#1f1d1a` |
| `--ink` text and borders | `#1c1a17` | `#f1ece3` |
| `--line` borders | `#1c1a17` | `#4a453e` |
| `--muted` text | `#6b655c` | `#a39b8e` |
| `--accent` | `#e8590c` | `#ff7a2f` |
| `--on-accent` | `#1c1a17` | `#1c1a17` |
| `--success` | `#1f7a4d` | `#4cc38a` |
| `--error` | `#c2362f` | `#ff6b63` |
| `--shadow` (hard) | `4px 4px 0 #1c1a17` | `4px 4px 0 #000` |

Contrast check: ink on accent is 4.9:1 or better. Never put white text on the orange.

**Category colors** (flat, used only on the small extension badge and the card's left edge):

| Category | Light | Dark |
|---|---|---|
| Video | `#2f6fdb` | `#6ea0f5` |
| Audio | `#1f9d6b` | `#4cc38a` |
| Image | `#c98a00` | `#f0b429` |
| Document | `#6b5bd6` | `#9d90f0` |
| PDF | `#d6423c` | `#ff7d76` |

Text on a category badge: use the card surface color on a solid category fill in light mode, ink on solid fill in dark mode (check 4.5:1).

### 1.2 DaisyUI theme update (`tailwind.config.js`)

```js
themes: [
  { 'converza-light': {
      'color-scheme': 'light',
      'primary': '#e8590c', 'primary-content': '#1c1a17',
      'base-100': '#f4f1ea', 'base-200': '#fffdf8', 'base-300': '#1c1a17',
      'base-content': '#1c1a17',
      'success': '#1f7a4d', 'error': '#c2362f', 'warning': '#c98a00',
      '--rounded-box': '0.625rem', '--rounded-btn': '0.5rem', '--rounded-badge': '0.25rem',
      '--border-btn': '2px', '--btn-focus-scale': '1', '--animation-btn': '0s',
  } },
  { 'converza-dark': {
      'color-scheme': 'dark',
      'primary': '#ff7a2f', 'primary-content': '#1c1a17',
      'base-100': '#161513', 'base-200': '#1f1d1a', 'base-300': '#4a453e',
      'base-content': '#f1ece3',
      'success': '#4cc38a', 'error': '#ff6b63', 'warning': '#f0b429',
      '--rounded-box': '0.625rem', '--rounded-btn': '0.5rem', '--rounded-badge': '0.25rem',
      '--border-btn': '2px', '--btn-focus-scale': '1', '--animation-btn': '0s',
  } },
],
```

Default theme follows `prefers-color-scheme`; the toggle overrides and persists it.

### 1.3 Typography

- **Headings:** **Bricolage Grotesque** (or **Archivo**), weight 700 to 800, Latin subset, self-hosted `woff2`, 40 KB or less, `font-display: swap`. Tight letter-spacing (`-0.02em`).
- **Body:** system font stack.
- **Labels, extensions, sizes, timers:** `ui-monospace, "SF Mono", Menlo, monospace`, uppercase for extensions.
- Sizes: page title 36px (28px on phones), section title 20px, card title 16px / 600, body 16px, meta 14px, minimum 12px.

### 1.4 Core component styles

```css
.card-x {
  background: var(--surface);
  border: 2px solid var(--line);
  border-radius: 10px;
  box-shadow: var(--shadow);
}
.btn-x {                                   /* primary button */
  background: var(--accent); color: var(--on-accent);
  border: 2px solid var(--line); border-radius: 8px;
  box-shadow: 3px 3px 0 var(--line); font-weight: 700;
  transition: transform .08s, box-shadow .08s;
}
.btn-x:active { transform: translate(3px, 3px); box-shadow: 0 0 0 var(--line); }   /* tactile press */
.btn-x-outline { background: var(--surface); color: var(--ink); /* same border and press */ }
.chip-x { border: 2px solid var(--line); border-radius: 6px; padding: 0 14px; height: 40px;
          font: 600 14px ui-monospace, monospace; text-transform: uppercase; background: var(--surface); }
.chip-x[aria-checked='true'], .chip-x:has(input:checked) { background: var(--accent); color: var(--on-accent); }
.ext-badge { font: 700 12px ui-monospace, monospace; border-radius: 4px; padding: 2px 6px;
             background: var(--cat); color: var(--surface); }
.focus-ring:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }
```
Page background is the flat `--bg`. Nothing else.

---

## 2. Layout fix: use the width

### 2.1 Container

- Replace the 640px column with a container: `max-width: 1200px; margin: 0 auto; padding: 0 16px` (24px at 640px and up, 32px at 1024px and up).
- The **header spans the same container**, so the logo's left edge lines up with the content's left edge and the theme toggle with the right edge.
- Footer line sits inside the same container, left aligned.

### 2.2 Breakpoints

| Width | Layout |
|---|---|
| under 768px (phone) | single column, full width, fixed bottom bar for Convert all (same as before) |
| 768 to 1023px (tablet) | single column, container max 760px centered, cards use the horizontal card layout (2.4) |
| 1024px and up (desktop) | **two zones:** left action panel (340px, sticky) + right file list (fills the rest), gap 24px |

### 2.3 Desktop with files (1024px and up)

```
+------------------------------------------------------------------------+
| [logo] Converza                                          (o)  (theme)   |
+------------------------------------------------------------------------+
| +-----------------+  +--------------------------------------------------+
| | ADD FILES       |  | +----------------------------------------------+ |
| | +- - - - - - -+ |  | | [thumb] report.pdf            [PDF]->[JPG]  x| | 
| | | drop or     | |  | | 16.1 MB                                      | |
| | | [Choose]    | |  | | Convert to (PNG)(JPG)(TXT)(HTML)(DOCX)(MD)   | |
| | +- - - - - - -+ |  | | > Options                  [ Convert to JPG ]| |
| |                 |  | +----------------------------------------------+ |
| | 3 files ready   |  | +----------------------------------------------+ |
| | [ Convert all ] |  | | [thumb] clip.mov              [MOV]->[MP4]  x| |
| | [Download ZIP ] |  | | ...                                          | |
| |                 |  | +----------------------------------------------+ |
| | 1 converted     |  |                                                  |
| | this session    |  |                                                  |
| +-----------------+  +--------------------------------------------------+
```

- Left panel: `position: sticky; top: 80px; width: 340px`. Contents only: the compact dropzone, the file count and status summary, **Convert all** / **Download all (ZIP)**, and the session counter. Nothing else (no info cards).
- On desktop the bulk actions live in this panel, so the fixed bottom bar is **hidden at 1024px and up**.
- Right zone: file cards stacked, full width of the zone.

### 2.4 Desktop empty state

- No split layout. One large dropzone centered, `max-width: 820px`, min height 320px, with the title above and the five category tiles below (tiles in one row of five).
- Title 36px, left aligned inside the dropzone's column or centered; either is fine, but keep it consistent with the card style (border, hard shadow).
- When the first file is added, animate to the split layout (simple fade, no layout animation).

### 2.5 File card (horizontal layout from 768px)

Grid: `64px 1fr auto`.

- Row 1: thumbnail (64x64, 2px border, 6px radius) | name (16px / 600, single line, truncate) + meta in mono (`PDF · 16.1 MB`) | the flow badges `[PDF] → [JPG]` and the remove button.
- Row 2 (spans all columns): "Convert to" chips in **one line**, wrapping only if needed.
- Row 3: Options toggle on the left, the primary action on the right (`Convert to JPG`, width auto, min 200px, 48px high).
- Running: the stripe bar and status span the full card width under the chips.
- Done: result row with size, savings badge, **Download** and **Convert again** on one line.
- On phones the same content stacks vertically with full-width buttons (as in the first spec).

### 2.6 PDF page gallery (fix the cramped scroll box)

- Open **inline inside the card**, below the result row, no inner scrolling box.
- Grid: `repeat(auto-fill, minmax(140px, 1fr))`, gap 12px. That is about 6 columns on desktop, 3 on phones.
- Each page tile: thumbnail with 2px border, page number label in mono, tap to enlarge (lightbox with arrow keys and Esc), download button on the lightbox.

---

## 3. Motion (small, mechanical, human)

Keep motion rare and physical, like a real tool.

| Moment | Effect |
|---|---|
| Button press | moves 3px down-right while the hard shadow collapses (see `.btn-x:active`) |
| Chip select | snaps to the accent fill, no easing |
| Card added | 150ms fade + 6px rise, stagger 40ms |
| Running | **hazard-stripe progress bar**: flat accent stripes moving left to right (flat color, no gradient fill) |
| Done | **"DONE" stamp**: a small bordered label slams onto the card corner (scale 1.35 to 1, rotate -6deg to -3deg, 140ms), once per job, plus a light haptic on Android |
| Theme toggle | instant swap or 150ms color transition |

```css
.stripes {
  height: 10px; border: 2px solid var(--line); border-radius: 6px; overflow: hidden;
  background: repeating-linear-gradient(45deg, var(--accent) 0 10px, transparent 10px 20px);
  background-size: 28px 28px; animation: march .8s linear infinite;
}
@keyframes march { to { background-position: 28px 0; } }
.progress-fill { height: 100%; background: var(--accent); }          /* when real % is known: solid bar */

.stamp { position: absolute; top: 12px; right: 56px; padding: 2px 10px; border: 2px solid var(--success);
         color: var(--success); font: 800 14px ui-monospace, monospace; letter-spacing: .1em;
         transform: rotate(-3deg); animation: slam .14s ease-out; }
@keyframes slam { from { transform: scale(1.35) rotate(-6deg); opacity: 0; } to { transform: scale(1) rotate(-3deg); opacity: 1; } }
```

(The only gradient syntax allowed anywhere is the flat stripe pattern above.) Animate only `transform` and `opacity`, plus the progress width and stripe offset. With `prefers-reduced-motion`, the stripes stop (static pattern) and the stamp just appears.

---

## 4. Logo and wordmark

- Mark: two flat arrows (swap) in ink on a solid orange rounded square (28px, 2px border, 3px hard shadow).
- Wordmark: "Converza" in the heading font, 20px, 800.
- Favicon: same mark as SVG, flat.
- While any job runs, the arrows rotate slowly (kept from the polish spec).

---

## 5. Empty state details (flat, with personality)

- Title: "Turn any file into **[PDF]**" with the rotating word kept, but the word sits on a flat orange highlight block (accent background, ink text, 4px radius, slight -1deg tilt). No gradient text.
- Subtitle: "Private, fast, and it never leaves your device."
- Dropzone: 2px dashed ink border, surface fill, hard shadow, upload icon in a flat accent square (48px, 2px border). Drag-over: border turns solid, background becomes a flat tint of the accent (12%), shadow moves 2px.
- Category tiles: flat squares with a 2px border, icon in the category color, mono label under it. Hover lifts by moving the shadow.

---

## 6. Info sheet and toasts

- Keep the content from the earlier specs. Restyle: 2px border, hard shadow, flat surface, radius 10px. On desktop it opens as a **right-side drawer** (width 420px, full height) instead of a centered modal; on phones it stays a bottom sheet.
- Toasts: flat, bordered, hard shadow, top right on desktop, top center on phones.

---

## 7. Copy (plain and short)

| Place | Text |
|---|---|
| Title | Turn any file into [PDF/MP3/PNG/DOCX/GIF] |
| Subtitle | Private, fast, and it never leaves your device. |
| Dropzone | Drop files here, or choose them |
| Drag over | Release to add |
| Ready button | Convert to JPG |
| Queued | Waiting in queue |
| Running | Converting... 42% |
| Done | Done |
| Done buttons | Download JPG, Convert again |
| Error | Conversion failed |
| Error hint | Try a smaller file or another format. |
| Bulk | Convert all (3), Converting 2 of 3, Download all (ZIP) |
| Footer | Files delete automatically after 1 hour. 7 converted this session. |

No exclamation marks, no jokes, no rotating quips.

---

## 8. Acceptance checklist

**Width and layout**
- [ ] At 1366x768 the content spans the container (about 1200px) and the header aligns with it. No narrow strip in the middle.
- [ ] At 1024px and up the left action panel is sticky and the file list fills the remaining width.
- [ ] At 1920x1080 the layout is still centered at 1200px and the flat background makes the gutters look intentional.
- [ ] Each file card on desktop is horizontal: thumbnail, details, chips on one line, action at the right.
- [ ] The PDF page gallery opens inline in a multi-column grid without an inner scroll box.
- [ ] At 390px everything stacks, nothing scrolls horizontally, and the fixed bottom bar shows.

**Look**
- [ ] Search the CSS: no `gradient` except the stripe pattern, no `blur`, no `backdrop-filter`, no glow shadows, no violet or sky-blue.
- [ ] Borders are 2px, shadows are hard offsets, radii are 4 to 10px (no pills).
- [ ] Orange is the only accent. Ink on orange passes 4.5:1.
- [ ] Squint test: take a screenshot, blur your eyes. It should read as warm paper, black outlines, one orange accent.
- [ ] Both themes are finished and consistent.

**Behavior kept**
- [ ] All five card states, bulk actions, Info drawer, thumbnails, flow header, real progress, savings badge and tab-title progress still work.
- [ ] CSS is 120 KB or less, one font file is 40 KB or less, no external requests.

---

## 9. Work order

1. Replace tokens and both DaisyUI themes. Delete gradient, glow, blur, confetti, floating chips, pill radii. Rebuild `app.css`.
2. New container and header alignment, breakpoints, desktop split layout, hide the bottom bar at 1024px and up.
3. Horizontal card layout (768px and up) and the sticky left panel.
4. Restyle components: buttons with tactile press, chips, badges, thumbnails, dropzone, category tiles, Info drawer, toasts.
5. Stripe progress bar, DONE stamp, inline PDF page grid and lightbox.
6. Plain copy pass, logo and favicon, then run the checklist at 390, 768, 1024, 1366 and 1920px in both themes.
