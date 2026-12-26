#!/usr/bin/env python3
"""Send push reminders before each card's prelims.

Run every ~15 minutes by .github/workflows/remind.yml.

Two alerts per card, each sent once:
  "24h"  once the prelims are 24 h away (until 90 min before)
  "1h"   once the prelims are 90 min away (until 30 min after they start);
         90 min, not 60, because GitHub often runs the 15-min timer late

GitHub's scheduler can run late or skip runs, so an alert is "due" from its
time onward rather than inside a fixed window; sent.json (committed by the
workflow) records what already went out, so nothing is sent twice.

Events come from events.json (Wikipedia, weekly) plus test_events.json
(hand-added cards, e.g. a fake card for testing).

Secrets (environment):
  VAPID_PRIVATE_KEY   base64url raw P-256 private key
  PUSH_SUBSCRIPTIONS  one code per line, as shown in the app's Alerts screen
                      ("FA1.<base64url JSON>"); raw subscription JSON also works

Usage:
  python3 remind.py              # send what is due, update sent.json
  python3 remind.py --dry-run    # show what would be sent, change nothing
  python3 remind.py --test       # send one test push to every subscription now
"""
import argparse
import base64
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SENT_FILE = os.path.join(HERE, "sent.json")
APP_URL = "https://darynjosephcarroll-bot.github.io/fight-alerts/"
# Apple's push service requires a contact (mailto: or https:) in the VAPID claims.
VAPID_SUB = "https://darynjosephcarroll-bot.github.io"  # bare host only (py_vapid rule)

ALERTS = [
    # kind, how long before start it becomes due, until when it is still worth sending
    ("24h", timedelta(hours=24), timedelta(minutes=-90)),
    ("1h", timedelta(minutes=90), timedelta(minutes=30)),
]
KEEP_SENT_DAYS = 14


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def parse_utc(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load_events():
    events = list(load_json(os.path.join(HERE, "events.json"), {"events": []})["events"])
    extra = load_json(os.path.join(HERE, "test_events.json"), {"events": []})
    events += extra.get("events", [])
    return events


def load_subscriptions():
    subs, bad = [], 0
    for line in os.environ.get("PUSH_SUBSCRIPTIONS", "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.startswith("FA1."):
                raw = line[4:]
                raw += "=" * (-len(raw) % 4)
                line = base64.urlsafe_b64decode(raw).decode()
            sub = json.loads(line)
            assert sub["endpoint"] and sub["keys"]["p256dh"] and sub["keys"]["auth"]
            subs.append(sub)
        except Exception:
            bad += 1
            print("WARNING: skipped a subscription line that isn't a valid code")
    return subs, bad


def short_label(e):
    # "UFC 335: Oliveira vs. Lopes" stays as is; others get the main event.
    if ":" in e["name"] or not e.get("main_event"):
        return e["name"]
    return "%s: %s" % (e["name"], e["main_event"])


def message(e, kind, now):
    start = parse_utc(e.get("prelims_utc") or e["main_card_utc"])
    has_prelims = e.get("prelims_utc") and e.get("main_card_utc") and e["prelims_utc"] != e["main_card_utc"]
    what = "Prelims" if has_prelims else "Card"
    mins = round((start - now).total_seconds() / 60)
    if mins <= 0:
        when = "starting now"
    elif mins <= 100:
        when = "in about %d min" % mins if kind != "1h" or abs(mins - 60) > 10 else "in about 1 hour"
    elif mins >= 20 * 60:
        when = "tomorrow"
    else:
        when = "in about %d hours" % round(mins / 60)
    body = "%s %s" % (what, when)
    if e.get("approx", True):
        body += " (approx. time)"
    where = load_json(os.path.join(HERE, "watch.json"), {}).get("promotions", {}).get(e.get("promotion"), {}).get("watch") or []
    if where:
        body += " · " + where[0]["name"]
    title = short_label(e)
    if kind == "24h":
        title = ("Fight tomorrow: " if when == "tomorrow" else "Coming up: ") + title
    else:
        title = "Starting soon: " + title
    return {
        "title": title,
        "body": body,
        "tag": "%s-%s" % (e["id"], kind),
        "url": APP_URL + "#e/" + e["id"],
    }


def due_alerts(events, sent, now):
    out = []
    for e in events:
        t = e.get("prelims_utc") or e.get("main_card_utc")
        if not t:
            continue
        start = parse_utc(t)
        for kind, before, until in ALERTS:
            key = "%s|%s" % (e["id"], kind)
            if key in sent:
                continue
            if start - before <= now < start + until:
                out.append((key, e, kind))
    return out


def send(subs, payload, private_key):
    """Send to every subscription. Returns (delivered, problems): delivered is
    True if the alert shouldn't be retried; problems lists phones that missed it."""
    from pywebpush import WebPushException, webpush

    ok = gone = 0
    problems = []
    for n, sub in enumerate(subs, 1):
        host = sub["endpoint"].split("/")[2]
        try:
            webpush(
                subscription_info=sub,
                data=json.dumps(payload),
                vapid_private_key=private_key,
                vapid_claims={"sub": VAPID_SUB},
                ttl=3600,
                headers={"Urgency": "high"},
            )
            ok += 1
            print("  sent to %s" % host)
        except WebPushException as err:
            code = err.response.status_code if err.response is not None else None
            if code in (404, 410):
                gone += 1
                problems.append("code %d in PUSH_SUBSCRIPTIONS has expired (%s): that phone needs a new code" % (n, code))
                print("  subscription on %s expired (%s); remove its code from PUSH_SUBSCRIPTIONS" % (host, code))
            else:
                problems.append("push to code %d failed (%s)" % (n, code))
                print("  FAILED on %s: %s %s" % (host, code, (err.response.text[:200] if err.response is not None else err)))
        except Exception as err:  # network trouble etc.: don't let one phone stop the others
            problems.append("push to code %d failed (%s)" % (n, type(err).__name__))
            print("  FAILED on %s: %s" % (host, type(err).__name__))
    # Retry next run only if every live subscription failed for a temporary reason.
    return ok > 0 or gone == len(subs), problems


def report(problems):
    """Turn the run red so GitHub emails the owner; the workflow still commits sent.json."""
    for p in dict.fromkeys(problems):
        print("::error::%s" % p)
    sys.exit(1 if problems else 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--now", help="pretend it is this UTC time (ISO), for testing")
    args = ap.parse_args()

    now = parse_utc(args.now) if args.now else datetime.now(timezone.utc)
    subs, bad = load_subscriptions()
    key = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    print("%s UTC, %d subscription(s)" % (now.strftime("%Y-%m-%d %H:%M"), len(subs)))

    if args.test:
        if not (subs and key):
            sys.exit("Need VAPID_PRIVATE_KEY and PUSH_SUBSCRIPTIONS to send a test.")
        _, problems = send(subs, {"title": "Fight Alerts test", "body": "Alerts work on this phone ✓", "tag": "test", "url": APP_URL}, key)
        report(problems)

    state = load_json(SENT_FILE, {"sent": {}})
    sent = state["sent"]
    due = due_alerts(load_events(), sent, now)
    if not due:
        print("Nothing due.")
    problems = []
    for k, e, kind in due:
        payload = message(e, kind, now)
        print("DUE %s -> %s | %s" % (k, payload["title"], payload["body"]))
        if args.dry_run:
            continue
        if not (subs and key):
            print("  no subscriptions or key; skipping (not marked sent)")
            delivered, missed = False, ["no phone codes or VAPID key: nobody is getting alerts"]
        else:
            delivered, missed = send(subs, payload, key)
            if bad:
                missed.append("%d line(s) in PUSH_SUBSCRIPTIONS are not valid codes" % bad)
        stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        if delivered:
            sent[k] = stamp
        # An undelivered alert is retried every run; go red (one email) only the first time.
        if missed and k + "|problem" not in sent:
            problems += missed
            sent[k + "|problem"] = stamp

    # Forget alerts for long-past cards so the file stays small.
    cutoff = now - timedelta(days=KEEP_SENT_DAYS)
    for k in [k for k, v in sent.items() if parse_utc(v) < cutoff]:
        del sent[k]

    if not args.dry_run:
        with open(SENT_FILE, "w") as f:
            json.dump({"sent": dict(sorted(sent.items()))}, f, indent=1)
            f.write("\n")
        report(problems)


if __name__ == "__main__":
    main()
