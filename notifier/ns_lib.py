"""NiyamSetu helpers: settings, fetchers and Telegram sender."""
import hashlib
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

import feedparser
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG_PATH = os.path.join(ROOT, "notifier", "config.json")
STATE_PATH = os.path.join(ROOT, "state", "seen.json")
ALERTS_PATH = os.path.join(ROOT, "alerts", "alerts.json")
IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept-Language": "en-IN,en;q=0.9",
}
TAB_LABEL = {"institutes": "Indian Institutes", "regulators": "Regulators",
             "international": "International", "judiciary": "Judiciary",
             "general": "Taxmann and General"}
KEEP_SEEN = 1500      # remembered links per source
KEEP_ALERTS = 1000    # entries kept in alerts.json
FAIL_WARN_AFTER = 6   # consecutive failed runs (~12 hours) before a warning


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def item_id(link, title):
    key = (link or "").strip().lower() or (title or "").strip().lower()
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


# ---------- fetchers ----------
def fetch_rss(src):
    # "insecure": the site's own certificate is broken; read its public page anyway
    r = requests.get(src["url"], headers=HEADERS, timeout=40, verify=not src.get("insecure"))
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    match = re.compile(src["match"], re.I) if src.get("match") else None
    items, total = [], 0
    for e in feed.entries:
        title = clean(e.get("title"))
        link = e.get("link") or e.get("id") or ""
        if not (title or link):
            continue
        total += 1
        if match and not (match.search(title) or match.search(link)):
            continue
        items.append({"title": title or link, "link": link})
    if total == 0:
        raise ValueError("feed had no entries")
    return items


def fetch_page(src, keywords):
    r = requests.get(src["url"], headers=HEADERS, timeout=40, verify=not src.get("insecure"))
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    match = re.compile(src["match"], re.I) if src.get("match") else None
    host = urlparse(src["url"]).netloc.replace("www.", "")
    items, seen_links = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        link = urljoin(r.url, href)
        text = clean(a.get_text(" ")) or clean(a.get("title"))
        is_pdf = link.lower().split("?")[0].endswith(".pdf")
        if is_pdf and len(text) < 6:
            text = os.path.basename(urlparse(link).path)
        if len(text) < 15 and not is_pdf:
            continue
        same_site = host in urlparse(link).netloc
        if not (same_site or is_pdf):
            continue
        if match and not (match.search(text) or match.search(link)):
            continue
        if not match and not (is_pdf or keywords.search(text) or keywords.search(link)):
            continue
        if link in seen_links:
            continue
        seen_links.add(link)
        items.append({"title": text[:300], "link": link})
    if not items:
        raise ValueError("no matching links found on the page")
    return items


# ---------- telegram ----------
def send(token, chat_id, text, topic=None):
    if not token:
        print("  (no TELEGRAM_BOT_TOKEN; would send):", text.replace("\n", " | ")[:160])
        return True
    data = {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
            "disable_web_page_preview": True}
    if topic:
        data["message_thread_id"] = topic
    for _ in range(3):
        resp = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                             data=data, timeout=30)
        if resp.status_code == 429:
            time.sleep(int(resp.json().get("parameters", {}).get("retry_after", 5)) + 1)
            continue
        if not resp.ok:
            print("  Telegram error:", resp.status_code, resp.text[:200])
        time.sleep(1.1)
        return resp.ok
    return False


def fmt(src, item):
    return (f"<b>{html.escape(src['name'])}</b>\n"
            f"{html.escape(item['title'])}\n"
            f"<a href=\"{html.escape(item['link'], quote=True)}\">Open on official site</a>")


