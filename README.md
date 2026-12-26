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
- `corrections.json` is a hand-kept list of fixes for cards Wikipedia gets wrong or leaves out (wrong day, known start time, missing card).
- `watch.json` is a hand-kept where-to-watch table (US), dated.

Event data from Wikipedia, licensed CC BY-SA 4.0.

## Reminders (Phase 4)

- In the app: bell → **Turn on alerts** (home-screen app only, iOS 16.4+) → it shows a code (`FA1.…`) to text to Daryn.
- `remind.py`, run every ~15 min by `.github/workflows/remind.yml`: sends a push ~24 h and ~1 h before each card's prelims (`events.json` + hand-added `test_events.json`), using `pywebpush`.
- `sent.json` (committed by the Action) records what went out, so nothing is sent twice even when GitHub's timer runs late.
- If a phone's code has expired, a push fails, or the codes/key are missing when an alert is due, the run goes red once for that alert so GitHub emails the repo owner.
- Secrets: `VAPID_PRIVATE_KEY` (private half of the key pair; the public half is in `app.js`) and `PUSH_SUBSCRIPTIONS` (one code per line).
- `python3 remind.py --dry-run [--now 2026-12-12T21:05:00Z]` shows what would be sent. Actions → Reminders → Run workflow with "test" ticked sends a test push now.
- GitHub pauses scheduled workflows after 60 days with no commits; the weekly refresh and `sent.json` commits keep it alive.
