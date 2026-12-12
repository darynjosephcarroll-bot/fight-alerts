# fight-alerts

A small home-screen web app with upcoming UFC, RIZIN, BKFC and RAF cards, where to watch, and reminders before the prelims.

## App (Phase 2)

Plain HTML/CSS/JS, no build step: `index.html`, `app.css`, `app.js`, `sw.js` (offline), `manifest.webmanifest`, icons (`icon.svg` is the source).
Hosted on GitHub Pages: https://darynjosephcarroll-bot.github.io/fight-alerts/

Run locally: `python3 -m http.server 8767`, then open http://localhost:8767.

## Data (Phase 1)

```
python3 fetch.py          # fetch from Wikipedia, write events.json
python3 fetch.py --cache  # reuse saved responses in .cache/ (for development)
```

- Python 3.9+, standard library only.
- Two Wikipedia API requests per run (list pages, then event pages), with a descriptive User-Agent.
- Start times are typical times per promotion and region (`approx: true`); see the start-time comments in `fetch.py` for sources.
- `watch.json` is a hand-kept where-to-watch table (US), dated.

Event data from Wikipedia, licensed CC BY-SA 4.0.
