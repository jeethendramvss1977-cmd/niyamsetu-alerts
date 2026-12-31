"""NiyamSetu alert checker.

Checks official RSS feeds and update pages, sends anything new to the right
Telegram topic, and keeps a log in alerts/alerts.json (read by the laptop
OneDrive copier). Runs on GitHub Actions every 2 hours.
"""
import html
import os
import re
import sys
from datetime import datetime

from ns_lib import (ALERTS_PATH, CFG_PATH, FAIL_WARN_AFTER, IST, KEEP_ALERTS, KEEP_SEEN,
                    STATE_PATH, TAB_LABEL, fetch_page, fetch_rss, fmt, item_id,
                    load_json, save_json, send)
from ns_dedup import Deduper


# ---------- main ----------
def main():
    cfg = load_json(CFG_PATH, {})
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = cfg["telegram_chat_id"]
    topics = cfg["topics"]
    keywords = re.compile(cfg["keywords"], re.I)
    max_msgs = int(cfg.get("max_messages_per_source", 8))
    only = set(sys.argv[1:])  # optional: run just some source ids

    state = load_json(STATE_PATH, {})
    seen_all = state.setdefault("seen", {})
    health = state.setdefault("health", {})
    alerts = load_json(ALERTS_PATH, [])
    now = datetime.now(IST)
    first_ever = not seen_all
    summary = {"ok": 0, "failed": [], "new": 0, "seeded": [], "dupes": 0}
    dedup = Deduper(state, now)

    for src in cfg["sources"]:
        sid = src["id"]
        if only and sid not in only:
            continue
        print(f"- {src['name']} ({src['type']})")
        h = health.setdefault(sid, {"fails": 0, "warned": False})
        try:
            items = fetch_rss(src) if src["type"] == "rss" else fetch_page(src, keywords)
        except Exception as exc:  # network blocks, timeouts, layout changes
            h["fails"] += 1
            h["error"] = str(exc)[:200]
            summary["failed"].append(src["name"])
            print("  failed:", h["error"])
            if h["fails"] >= FAIL_WARN_AFTER and not h["warned"]:
                send(token, chat_id,
                     f"⚠️ NiyamSetu could not read <b>{html.escape(src['name'])}</b> for about "
                     f"{h['fails'] * 2} hours.\nIt may be blocking cloud servers or has changed its page. "
                     f"Alerts from it are paused until it works again.")
                h["warned"] = True
            continue

        if h.get("warned"):
            send(token, chat_id, f"✅ NiyamSetu can read <b>{html.escape(src['name'])}</b> again.")
        health[sid] = {"fails": 0, "warned": False, "last_ok": now.isoformat(timespec="minutes")}
        summary["ok"] += 1

        seen = seen_all.get(sid)
        ids = [item_id(i["link"], i["title"]) for i in items]
        if seen is None:  # first time for this source: remember, don't flood
            seen_all[sid] = ids[:KEEP_SEEN]
            dedup.remember(items, src["name"])
            summary["seeded"].append(src["name"])
            print(f"  first run: remembered {len(ids)} items")
            continue

        seen_set = set(seen)
        new = [(i, iid) for i, iid in zip(items, ids) if iid not in seen_set]
        fresh = []
        for item, iid in new:  # same circular already sent by another source?
            by = dedup.earlier(item)
            if by:
                print(f"  skipped duplicate (already from {by}): {item['title'][:90]}")
                summary["dupes"] += 1
            else:
                fresh.append((item, iid))
                dedup.remember([item], src["name"])
        print(f"  {len(items)} items, {len(new)} new, {len(fresh)} to send")
        if fresh:
            topic = topics.get(src["tab"])
            to_send = list(reversed(fresh[:max_msgs]))  # oldest first
            for item, iid in to_send:
                send(token, chat_id, fmt(src, item), topic)
                alerts.append({"id": iid, "time": now.isoformat(timespec="minutes"),
                               "tab": src["tab"], "tab_label": TAB_LABEL[src["tab"]],
                               "source": src["name"], "title": item["title"],
                               "link": item["link"]})
            if len(fresh) > max_msgs:
                send(token, chat_id,
                     f"…and {len(fresh) - max_msgs} more new items on "
                     f"<a href=\"{html.escape(src['url'], quote=True)}\">{html.escape(src['name'])}</a>.",
                     topic)
            summary["new"] += len(fresh)
        dedup.remember(items, src["name"])
        seen_all[sid] = (ids + [s for s in seen if s not in set(ids)])[:KEEP_SEEN]

    if first_ever and not only:
        send(token, chat_id,
             f"🔔 <b>NiyamSetu is now watching {summary['ok']} sources.</b>\n"
             f"New notifications, circulars and amendments will arrive in each topic, "
             f"checked every 2 hours."
             + (f"\nCould not read yet: {html.escape(', '.join(summary['failed']))}."
                if summary["failed"] else ""))

    state["last_run"] = now.isoformat(timespec="minutes")
    save_json(STATE_PATH, state)
    save_json(ALERTS_PATH, alerts[-KEEP_ALERTS:])
    print(f"\nDone: {summary['ok']} read, {len(summary['failed'])} failed, "
          f"{summary['new']} new, {summary['dupes']} duplicates skipped, "
          f"{len(summary['seeded'])} first-time.")


if __name__ == "__main__":
    main()
