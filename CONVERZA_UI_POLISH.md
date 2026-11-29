# Converza: UI Polish Spec (v2, "make it feel good")

> Give this file to the agent **after** `CONVERZA_UI_SPEC.md`. The structure, states, routes and layout from that spec are correct and stay exactly as they are. This file adds **personality, depth and delight** on top. Do not remove or reorganize anything that already works (the cards, chips, progress, ZIP download and the page gallery are all good).

---

## 0. Diagnosis

The current build is clean but flat: one gray-on-black surface, one blue, no motion, no visuals of the user's own files, and the empty screen explains nothing. Nothing makes the user smile or feel that something happened.

**Direction: "calm, glossy, alive".** Still one column and still fast, but with:
1. a soft gradient identity (sky to violet),
2. real previews of the user's files,
3. a signature "A → B" conversion visual on every card,
4. satisfying motion at the moments that matter (add, convert, done),
5. useful, slightly playful microcopy.

**Important:** all of this renders in the *user's browser*, not on the Termux phone. Animations cost the server nothing. The only rule is to keep static files small and animate only `transform` and `opacity`.

---

## 1. Visual identity

### 1.1 Gradient (the one brand element)

Add these CSS variables in `ui-build/input.css`:

```css
:root[data-theme='converza-dark'] {
  --grad: linear-gradient(135deg, #38bdf8, #818cf8);
  --on-grad: #06121c;
  --glow-a: rgba(56, 189, 248, .14);
  --glow-b: rgba(129, 140, 248, .14);
  --card-hi: rgba(255, 255, 255, .04);   /* top highlight on cards */
}
:root[data-theme='converza-light'] {
  --grad: linear-gradient(135deg, #0369a1, #4f46e5);   /* dark enough for white text */
  --on-grad: #ffffff;
  --glow-a: rgba(14, 165, 233, .16);
  --glow-b: rgba(99, 102, 241, .14);
  --card-hi: rgba(255, 255, 255, .9);
}
.grad-text { background: var(--grad); -webkit-background-clip: text; background-clip: text; color: transparent; }
```

Use the gradient on: the logo mark, the page title word, primary buttons, the selected chip, the progress bar fill, the dropzone icon circle. Nowhere else.

### 1.2 Background atmosphere (static, free to render)

```css
body {
  background:
    radial-gradient(620px 420px at 8% -8%, var(--glow-a), transparent 65%),
    radial-gradient(520px 420px at 100% 0%, var(--glow-b), transparent 65%),
    var(--app-bg);                  /* theme base-100 color */
  background-attachment: fixed;
}
```
No blur filters, no `backdrop-filter`, no animated backgrounds.

### 1.3 Cards get depth

```css
.card-x {
  background: linear-gradient(180deg, var(--card-hi), transparent 40%), var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 16px;
  box-shadow: 0 1px 0 var(--card-hi) inset, 0 8px 24px -16px rgba(0,0,0,.5);
  transition: border-color .15s, transform .15s;
}
.card-x:hover { border-color: color-mix(in srgb, var(--cat, #38bdf8) 55%, var(--border)); }
```
Each card gets a category color via a class (`cat-video`, `cat-audio`, `cat-image`, `cat-doc`, `cat-pdf`) that sets `--cat` (`#38bdf8`, `#34d399`, `#fbbf24`, `#818cf8`, `#fb7185`). Apply it as a 3px left accent: `box-shadow: inset 3px 0 0 var(--cat)`.

### 1.4 Typography

- Title and headings: one display font, **self-hosted** (`static/fonts/`), Latin subset, `woff2`, 30 KB or less. Recommended: **Sora** or **Space Grotesk** (variable, weights 500 to 700). Use `font-display: swap`. Body stays on the system font stack.
- Title size 30px on phones, 40px at 768px and up. Letter-spacing `-0.02em`.

### 1.5 Logo and favicon

- Logo mark: the swap arrows with the gradient stroke. While any job is running, the arrows rotate (see 3.5).
- Add `static/favicon.svg` (same mark on a rounded gradient square) and link it in `base.html`.

---

## 2. Screen-by-screen upgrades

### 2.1 Empty state (the first impression)

**Title with a rotating word** (pure CSS, no JS):

```html
<h1 class="title">Turn any file into
  <span class="swap grad-text"><span class="swap-track">
    <span>PDF</span><span>MP3</span><span>PNG</span><span>DOCX</span><span>GIF</span><span>PDF</span>
  </span></span>
</h1>
```
```css
.swap { display:inline-block; height:1.25em; overflow:hidden; vertical-align:bottom; }
.swap-track { display:flex; flex-direction:column; animation: swap 10s cubic-bezier(.7,0,.3,1) infinite; }
.swap-track span { height:1.25em; line-height:1.25em; }
@keyframes swap {
  0%,16%{transform:translateY(0)}      20%,36%{transform:translateY(-1.25em)}
  40%,56%{transform:translateY(-2.5em)} 60%,76%{transform:translateY(-3.75em)}
  80%,96%{transform:translateY(-5em)}   100%{transform:translateY(-6.25em)}
}
```
The last span repeats the first, so the loop is seamless. Subtitle below: "Private, fast, and it never leaves your device."

**Floating format chips around the dropzone** (decoration, `aria-hidden`, `pointer-events:none`): 6 small pills (MP4, PNG, PDF, MP3, DOCX, GIF), each in its category color at 15% background, positioned around the dropzone edges, drifting with a slow `float` animation (`translateY(-6px)` to `6px`, 5 to 8 seconds, different delays). Hide the ones that would overlap text on 360px screens.

**Dropzone:** keep the dashed border but use the gradient: `border-image` is awkward with radius, so use a 2px dashed `color-mix(primary 45%)` border and a soft inner glow `box-shadow: inset 0 0 60px -30px var(--glow-a)`. The upload icon sits in a gradient circle (56px) that gently pulses (`scale 1` to `1.06`, 3s).

**Drag-over:** border turns solid primary, card scales to `1.01`, glow strengthens, floating chips speed up (animation-duration halves), text becomes "Release to add".

**Category tiles** under the dropzone (empty state only): five 64px tiles in a row (wrap on 360px): Video, Audio, Image, Document, PDF. Each has the category icon, label and its color at 15% background. Tapping one opens the Info sheet at that category's accordion. This tells the user what the tool can do without a formats grid.

### 2.2 File card: the signature "A → B" header

Replace the plain icon chip and meta line with a **conversion flow**:

```
 [thumb]  VISHWAGURU 23 TO 29 NOV...pdf         [x]
          [ PDF ]  ─────▶  [ JPG ]    16.1 MB
```

- `[thumb]` is a 56x56 rounded preview (section 2.3).
- `[ PDF ]` is a monospace extension badge in the category color. `[ JPG ]` is a gradient badge showing the **currently selected target**, which updates live when a chip is selected (small flip animation: `rotateX(90deg)` to `0` over 200ms).
- The arrow between them is an SVG line that animates a moving dash while the job is `running` (`stroke-dashoffset` animation) and stays still otherwise.

Tiny JS (about 15 lines): on `change` of the chip radios inside a card, set the target badge text and add the `.flip` class for 200ms.

### 2.3 Real file previews (thumbnails)

Add `GET /thumb/<job_id>`. Generate lazily on first request, cache as `uploads/<id>/thumb.jpg`, serve with a long cache header. Use one global semaphore so only one thumbnail runs at a time. 10 second timeout. On failure return 404 and the card falls back to the category icon (`onerror` hides the `<img>`).

| Category | Command |
|---|---|
| Image | `magick in.ext -auto-orient -thumbnail 160x160^ -gravity center -extent 160x160 -quality 70 thumb.jpg` |
| PDF (page 1) | `pdftoppm -jpeg -r 40 -f 1 -l 1 -singlefile in.pdf thumb` then scale to 160 wide |
| Video (frame at 1 s) | `ffmpeg -ss 1 -i in.ext -frames:v 1 -vf scale=160:-2 -y thumb.jpg` |
| Audio, Document | no thumbnail: use a **styled icon tile** (category icon on a soft category-color gradient) |

Markup: `<img src="/thumb/{{ job.id }}" loading="lazy" width="56" height="56" class="thumb" onerror="this.remove()">` over the icon tile as fallback.

### 2.4 Running state (make waiting feel good)

- **Real percentage for video and audio.** Run ffmpeg with `-progress pipe:1 -nostats`, read `out_time_ms` and divide by the duration from `ffprobe -v error -show_entries format=duration -of csv=p=0`. Store `job['progress']` (0 to 100) and `job['speed']`. For PDF to image, count output files against the page count (`pdfinfo`). Everything else stays indeterminate.
- **Bar:** 8px, gradient fill with a moving shine:

```css
.bar { height:8px; border-radius:999px; background:var(--border); overflow:hidden; }
.bar > i { display:block; height:100%; width:var(--p,0%); background:var(--grad);
           transition:width .4s ease; position:relative; }
.bar > i::after { content:''; position:absolute; inset:0;
  background:linear-gradient(90deg,transparent,rgba(255,255,255,.35),transparent);
  transform:translateX(-100%); animation:shine 1.2s linear infinite; }
@keyframes shine { to { transform:translateX(100%); } }
.bar.indeterminate > i { width:35%; animation: slide 1.1s ease-in-out infinite; }
@keyframes slide { 0%{transform:translateX(-100%)} 100%{transform:translateX(300%)} }
```
- **Status line:** `42%  ·  1.8x speed  ·  about 00:34 left`. Under 1 second elapsed show "Starting...". Without a percentage show only the elapsed timer.
- **Rotating friendly text** (changes every 4 seconds, picked from the list for the category): Video: "Warming up the encoder...", "Crunching frames...", "Almost there..."; Image: "Shuffling pixels...", "Polishing...", "Almost there..."; Document: "Reading pages...", "Rewriting...", "Almost there..."; PDF: "Turning pages...", "Rendering...", "Almost there...".

### 2.5 Done state (the reward moment)

Triggered once per job (the server sets `job['celebrated']=True` the first time the done partial is rendered and outputs `data-celebrate="1"` only then).

1. **Checkmark draws itself** (SVG stroke animation, 400ms).
2. **Card gets a success glow** for 1.2s (`box-shadow: 0 0 0 2px var(--success), 0 0 24px -4px var(--success)` fading out).
3. **Mini confetti burst**, 14 small pieces, 800ms, pure CSS transforms, removed afterwards:

```css
.confetti { position:absolute; inset:0; pointer-events:none; overflow:hidden; }
.confetti i { position:absolute; left:50%; top:45%; width:6px; height:10px; border-radius:2px; opacity:0;
              animation: burst .8s ease-out forwards; }
@keyframes burst { 0%{opacity:1; transform:translate(0,0) rotate(0)}
                   100%{opacity:0; transform:translate(var(--x),var(--y)) rotate(var(--r))} }
```
```js
document.body.addEventListener('htmx:afterSwap', e => {
  const c = e.target.closest('[data-celebrate]');
  if (!c || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const box = document.createElement('div'); box.className = 'confetti';
  const colors = ['#38bdf8','#818cf8','#34d399','#fbbf24','#fb7185'];
  for (let i = 0; i < 14; i++) {
    const p = document.createElement('i'), a = Math.random() * Math.PI * 2, d = 50 + Math.random() * 70;
    p.style.cssText = `--x:${Math.cos(a)*d}px;--y:${Math.sin(a)*d - 30}px;--r:${Math.random()*540-270}deg;background:${colors[i%5]}`;
    box.appendChild(p);
  }
  c.style.position = 'relative'; c.appendChild(box); setTimeout(() => box.remove(), 900);
  if (navigator.vibrate) navigator.vibrate(30);      // light haptic on Android
});
```
4. **Savings badge** next to the result size, computed on the server from `getsize(input)` and `getsize(output)`:
   - smaller: green pill "Saved 10.5 MB (-65%)"
   - larger: neutral gray pill "+2.1 MB"
   - ZIP of pages: "8 pages"
5. **Headline** picks one of: "Done!", "Fresh off the press", "All set", "Ready to go".
6. **Result preview** for images and single-page results: a small thumbnail of the output next to the badge (before/after feel). The existing page gallery for PDF to image stays; improve it by using the same card style and a 3-column grid, rounded thumbnails, and a subtle hover lift.

### 2.6 Error state (friendly, not scary)

Soft red card tint (error at 8%), alert icon, headline "That didn't work", one human sentence mapped from common failures (timeout: "This one is taking too long for the phone. Try a smaller file."; unsupported: "That format combination isn't supported."; otherwise: "Something went wrong while converting."), then **Retry** and a "Show details" disclosure with the stderr tail.

### 2.7 Bulk bar

Gradient primary button with count. While converting it shows a tiny segmented progress (one segment per file, filled as each completes). When everything is done it switches to "Download all (ZIP)" and gets the same glow pulse once.

### 2.8 Info sheet gets a "live" section

Add a card "Running on this phone" with: free storage (`shutil.disk_usage`), CPU load (`os.getloadavg()` inside try/except, hide if not available on Android), Python version, uptime of the server process, and tool versions. Add a line "This session: N files converted, X MB processed" (in-memory counters). It makes the self-hosted idea feel real.

---

## 3. Motion system

| Moment | Effect | Duration |
|---|---|---|
| Page load | header fades in, title words rise 8px | 250ms |
| Card added | fade + rise 8px, staggered `animation-delay: calc(var(--i) * 60ms)` | 250ms |
| Chip selected | scale 0.92 to 1.06 to 1 | 180ms |
| Button press | `transform: scale(.97)` on `:active` | 100ms |
| Target badge change | vertical flip | 200ms |
| Running | moving dash on the arrow, shine on the bar | loop |
| Done | check draw, glow, confetti, haptic | 400 to 1200ms |
| Card removed | fade + collapse height | 200ms |
| Theme toggle | colors cross-fade | 200ms |

### 3.5 "Busy" state for the whole page

HTMX events toggle `body.is-busy` while any job is `queued` or `running`:
- The logo arrows rotate (`animation: spin 1.4s linear infinite`).
- The browser tab title becomes `Converting 1/3... - Converza`, then `Done ✓ - Converza`, then back to `Converza`.

### 3.6 Motion rules (non-negotiable)

- Animate only `transform` and `opacity` (plus the bar width). No layout-shifting animations, no blur, no `backdrop-filter`.
- Wrap every non-essential animation in `@media (prefers-reduced-motion: no-preference)`. With reduced motion: no float, no swap, no confetti, no shine; the bar is static.
- Nothing loops forever except the running states and the (slow) empty-state decoration, which stops as soon as files are added.

---

## 4. Microcopy upgrades

| Place | Text |
|---|---|
| Title | Turn any file into [PDF/MP3/PNG/DOCX/GIF] |
| Subtitle | Private, fast, and it never leaves your device. |
| Dropzone | Drop files here, or tap to browse |
| Drag over | Release to add |
| Slim dropzone | Add more files |
| Ready button | Convert to JPG (the label includes the selected target) |
| Done headline | Done! / Fresh off the press / All set / Ready to go |
| Done buttons | Download JPG, Convert again |
| Error | That didn't work |
| Bulk | Convert all (3), Converting 2 of 3..., Download all (ZIP) |
| Footer | Files delete automatically after 1 hour · 7 converted this session |

---

## 5. Light theme must look good too

Both themes get the same gradient, glows, depth and motion. In light mode: white cards with the `--card-hi` highlight, a soft `shadow-sm`, border `#e2e8f0`, glows at 16% opacity, and gradient buttons in the darker palette (white text). Test every state in both themes.

---

## 6. Performance budget

- `app.css` 120 KB or less (minified), own JS 10 KB or less, one font file 30 KB or less, favicon SVG under 2 KB.
- No external requests. All assets served from `static/`.
- Thumbnails: 160x160 JPEG, generated once and cached, one at a time.
- Animations stay at 60fps on a mid-range phone (check with Chrome DevTools performance panel at 4x CPU throttle).

---

## 7. Work order (ship in three passes, verify each)

**Pass 1: Identity (low risk, high impact)**
1. CSS variables, gradient, background glow, card depth, gradient buttons and chips, font and favicon.
2. Rotating-word title, floating chips, pulsing upload circle, category tiles, drag-over polish.
3. Staggered card entry, button press, chip pop.

**Pass 2: Cards that feel alive**
4. The A → B flow header with live target badge.
5. `/thumb/<id>` route, thumbnails, icon-tile fallback.
6. Gradient progress bar, rotating status text, real percentage for ffmpeg and page counting for PDF.
7. `body.is-busy`: spinning logo and tab title updates.

**Pass 3: Reward**
8. Done state: check draw, glow, confetti (once), haptic, savings badge, result preview, friendly headlines.
9. Friendly error state, bulk bar segments, Info sheet live section, session counters.
10. Reduced-motion pass, light-theme pass, performance check.

---

## 8. Acceptance checklist

- [ ] The first screen has movement and color: rotating title word, floating chips, gradient icon, category tiles.
- [ ] Adding a PDF, image or video shows a real thumbnail of the file.
- [ ] Every card shows `[SOURCE] → [TARGET]` and the target badge changes the moment a chip is tapped.
- [ ] Video conversions show a real percentage; others show a clear animated indeterminate bar.
- [ ] Finishing a conversion triggers the check animation, glow, confetti (once only), savings badge and a haptic on Android.
- [ ] The logo spins and the tab title shows progress while converting.
- [ ] The page still has one column, loads with no external requests and passes the size budget in section 6.
- [ ] With "reduce motion" enabled in the OS, nothing floats, loops or bursts.
- [ ] Light and dark themes both look polished in all states.
- [ ] Nothing from `CONVERZA_UI_SPEC.md` was broken (states, bulk bar, Info sheet, accessibility, tap targets).
