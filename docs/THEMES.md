# Theme system

The app is server-rendered Flask + Jinja with one stylesheet and vanilla JS, so the theme engine is plain CSS
variables. No UI framework or icon library was added (icons are an inline SVG sprite, `mom/templates/_icons.html`).

## The five themes

| id | Name | Type | Brand-500 | Accent-500 |
|---|---|---|---|---|
| `indigo` (default) | Indigo Ink | light | `#6366f1` | `#06b6d4` cyan |
| `lagoon` | Teal Lagoon | light | `#14b8a6` | `#f59e0b` amber |
| `rose` | Rose Quartz | light | `#f43f5e` | `#8b5cf6` violet |
| `saffron` | Saffron Grove | light | `#f97316` | `#16a34a` green |
| `midnight` | Midnight | dark | `#818cf8` | `#22d3ee` cyan |

## How it works

* `mom/static/themes.css` is **generated** by `python tools/gen_themes.py` from a palette table. Each
  `[data-theme="id"]` block defines RGB triplets (`--brand-50..950`, `--accent-50..950`, `--bg`, `--surface`,
  `--tint-1/2/3`, `--border`, `--text`, `--text-soft`, `--text-muted`, `--glow`, plus `--ok/--warn/--bad` (+ `-bg`),
  `--link`, `--btn`, `--btn-hover`, `--brand-soft-bg/fg`, `--side-1/2`).
  Use them as `rgb(var(--brand-600) / .5)`.
* `mom/static/style.css` contains **no hard-coded colours**; it maps tokens to short aliases (`--c-ink`, `--c-card` ...).
  Cards use the `--surface` token, which is why the dark theme works everywhere.
* `mom/static/theme.js` validates ids, applies `data-theme` on `<html>` synchronously, persists to `localStorage`
  (try/catch), builds the accessible palette popover (`[data-theme-switcher]` hosts; arrows/Home/End/Escape/outside click)
  and exposes `MomTheme.chartColors()` for canvas/SVG-attribute consumers.
* `base.html` has a tiny inline script in `<head>` that applies a *validated* saved theme before first paint (no flash).
* Charts are inline SVG styled with classes (`.fill-pos`, `.fill-neg`, `.fill-neu`, `.axis`) so they follow the theme
  without JS. The PDF report template (`report.html`) is intentionally always light for printing.
* The generator picks the button colour as the lightest brand shade with >= 4.5:1 contrast against white text, and prints
  contrast ratios for the main text pairs on every run.

## Add a theme

1. Add a row to `THEMES` in `tools/gen_themes.py` (`id, label, dark?, brand hex, accent hex`) and run it.
2. Add the same object to `THEMES` in `mom/static/theme.js` (label + 3 swatch colours).
3. Add the id to the array in the inline script in `mom/templates/base.html`.
4. Run `node --test tests/js/theme.test.js`; it fails if the three lists or the CSS tokens disagree.

## Motion

Fade-up, floating blobs, waveform and checklist illustration (SVG/CSS), scroll reveal. Reveal uses
IntersectionObserver plus a scroll/resize/hashchange sweep, so anchor jumps and fast scrolling never leave content hidden.
`prefers-reduced-motion` disables animation and shows everything immediately.
