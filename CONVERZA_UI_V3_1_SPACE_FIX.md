# Converza: UI v3.1 (fix the blank space on the files screen)

> Give this to the agent after `CONVERZA_UI_V3.md`. **Do not change the theme, colors, fonts, card style or the empty home page.** They are approved. Only change the layout of the screen that appears after files are added (desktop, 1024px and up). Phones and tablets stay as they are.

---

## 1. What is wrong (from the screenshot)

1. The footer and its divider float in the middle of the page, with a big dark empty area below them.
2. The two columns start at different heights (left panel top is about 20px lower than the card).
3. The left panel is short and holds almost nothing ("1 file ready").
4. Below the single file card, the right side is empty, so the page looks unfinished.
5. The home page looks great because one big dropzone fills the screen. The files screen has no equivalent anchor.

**Principle:** the page always fills the viewport. Every area is either content or an obvious, inviting drop target. No dead dark space.

---

## 2. Page frame

```css
body { min-height: 100dvh; display: flex; flex-direction: column; }
.site-header { height: 56px; }
main { flex: 1; width: 100%; max-width: 1200px; margin: 0 auto; padding: 24px 32px; }
.site-footer { margin-top: auto; border-top: 2px solid var(--line); padding: 16px 32px; /* inside the 1200px container */ }
```

- The footer is **pinned to the bottom of the viewport** (or after the content if the content is taller). Remove the divider and footer that currently sit right under the cards.
- Footer layout: left "Files delete automatically after 1 hour." and right "How it works".

## 3. Two columns, same top edge

```css
.workspace { display: grid; grid-template-columns: 340px 1fr; gap: 24px; align-items: start; }
.queue-panel { position: sticky; top: 80px; }   /* 56px header + 24px gap */
.file-column { display: flex; flex-direction: column; gap: 16px;
               min-height: calc(100dvh - 56px - 24px - 24px - 64px); }   /* viewport minus header, paddings, footer */
```

Both columns begin at exactly the same Y position (remove any extra top margin on the left panel).

## 4. Right column: cards + a "tray slot" that fills the rest

After the last file card, always render a **drop tray** that grows to fill the remaining height:

```css
.tray { flex: 1; min-height: 140px; display: flex; flex-direction: column; align-items: center; justify-content: center;
        gap: 10px; text-align: center; border: 2px dashed var(--line); border-radius: 10px; background: transparent; }
```

Content of the tray (same look as the home dropzone, just smaller):
- flat accent square icon (48px, 2px border, hard shadow) with an upload or plus icon
- "Drop more files here" (18px / 700)
- "or choose files" as a normal outline button
- "Up to 500 MB per file" (mono, 12px, muted)

Behavior:
- It is a real dropzone (click, drop and paste all add files). It replaces the small "Add more files" bar in the left panel.
- Drag-over: solid border, accent tint background at 12%, text "Release to add".
- It grows when there is little content and shrinks to its minimum height (140px) when the list is long.
- With 3 or more cards the tray can stay at the minimum height at the end of the list.

## 5. Left column: a real "Queue" panel

Replace the left panel with a useful, always-filled panel (no dropzone in it):

```
+---------------------------+
| QUEUE                     |   mono label
|                           |
| Ready          1          |
| Converting     0          |
| Done           0          |
| Failed         0          |
| ------------------------- |
| Total size     16.1 MB    |
|                           |
| [   Convert all (1)   ]   |   primary, always visible on desktop
| [  Download all (ZIP) ]   |   outline, disabled until 2+ are done
| [      Clear all      ]   |   text button
| ------------------------- |
| This session              |
| 1 converted · 5.6 MB      |
| ------------------------- |
| Engines  5 of 5 ready  >  |   opens the Info drawer
+---------------------------+
```

- The card is the same style as the file cards (2px border, hard shadow).
- Rows use mono text; numbers align right. Counts update through the same out-of-band HTMX swap as the bulk actions.
- "Convert all" is shown even for one file (disabled when nothing is ready). "Clear all" removes every card and its files (confirm with a native `confirm()` only if any job is running).

## 6. Make the single file card feel substantial

Blank space is worst with exactly one file, so the card shows more information:

- Larger thumbnail on desktop: **96x96** (it was 64x64).
- A **details line** under the name, from a quick probe run at upload time and cached in the job:
  - PDF: `8 pages · 16.1 MB` (`pdfinfo`)
  - Image: `4032 x 3024 · 3.1 MB` (`magick identify -format '%wx%h'`)
  - Video: `1920x1080 · 00:03:12 · 148 MB` (`ffprobe`)
  - Audio: `03:45 · 320 kbps · 8.4 MB` (`ffprobe`)
  - Document: `1,240 words · 38 KB` (simple count, skip if it fails)
- Probes must be fast, run with a 5 second timeout, and fail silently (show only the size if they fail).

## 7. Acceptance checklist

- [ ] At 1366x768 with one file: header, card, tray slot and footer fill the full height. No dead dark area anywhere.
- [ ] At 1920x1080 with one file: the same, with the tray slot taller and the footer at the very bottom.
- [ ] The tops of the Queue panel and the first card are on the same line.
- [ ] The footer is at the bottom of the viewport, not under the card.
- [ ] With 5 files the page scrolls normally, the Queue panel stays sticky, and the tray sits at the end with its minimum height.
- [ ] The tray accepts click, drag and drop, and paste.
- [ ] The Queue panel counts update live while jobs run.
- [ ] The theme, fonts, colors, empty home page and mobile layout are unchanged.
