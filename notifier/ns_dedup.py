"""Cross-source duplicate check for NiyamSetu.

The same circular or notification is often reported by several feeds
(CorpLawUpdates, TaxGuru, CAclubindia, Taxmann, PIB ...). Each item gets
"keys": its document number (e.g. "notification|58|2026|central tax") and a
normalised title. If any key was already seen from any source in the last
KEEP_DAYS days, the item is not sent again.
"""
import hashlib
import re
from datetime import datetime, timedelta

KEEP_DAYS = 60

KIND = r"(notification|circular|instruction|order|press release|public notice|trade notice)"
NUM_RE = re.compile(KIND + r"s?\s*(?:no\.?|number|#)?\s*:?\s*(\d{1,4})(?:\s*/\s*\d{1,3})?\s*/\s*(\d{4}|\d{2})\b", re.I)

# family words decide which series a number belongs to (Customs 5/2026 is not Central Tax 5/2026)
FAMILIES = [
    ("customs nt", r"customs\s*\(?\s*n\.?\s*t\.?\s*\)?"),
    ("customs add", r"customs\s*\(?\s*add\s*\)?|anti[- ]dumping"),
    ("customs cvd", r"customs\s*\(?\s*cvd\s*\)?"),
    ("customs", r"customs"),
    ("central tax rate", r"central tax\s*\(?\s*rate"),
    ("integrated tax rate", r"integrated tax\s*\(?\s*rate"),
    ("ut tax", r"union territory tax"),
    ("cess", r"compensation cess"),
    ("central tax", r"central tax|cgst"),
    ("integrated tax", r"integrated tax|igst"),
    ("gst", r"\bgst\b"),
    ("income tax", r"income[- ]?tax|cbdt|direct taxes"),
    ("dgft", r"dgft|foreign trade"),
    ("rbi", r"\brbi\b|reserve bank"),
    ("sebi", r"\bsebi\b"),
    ("mca", r"\bmca\b|corporate affairs|companies|\bllp\b"),
    ("excise", r"excise"),
]
FAMILIES = [(name, re.compile(rx, re.I)) for name, rx in FAMILIES]


def _norm_title(title):
    t = title or ""
    if " | " in t and len(t.split(" | ", 1)[0]) <= 30:  # "Custom Duty | CBIC ..." style prefixes
        t = t.split(" | ", 1)[1]
    t = re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()
    return t


def item_keys(item):
    """Keys that identify the same document across different sources."""
    keys = []
    text = f"{item.get('title', '')} {item.get('link', '')}".replace("-", " ")
    title = item.get("title", "")
    family = next((name for name, rx in FAMILIES if rx.search(title)), None) \
        or next((name for name, rx in FAMILIES if rx.search(text)), None)
    if family:  # without a family a bare number is too ambiguous to merge on
        for m in NUM_RE.finditer(text):
            kind = m.group(1).lower()
            num, year = int(m.group(2)), m.group(3)
            year = year if len(year) == 4 else "20" + year
            keys.append(f"doc|{kind}|{num}|{year}|{family}")
    nt = _norm_title(title)
    if len(nt) >= 25:
        keys.append("title|" + hashlib.sha1(nt.encode("utf-8")).hexdigest()[:16])
    return list(dict.fromkeys(keys))


class Deduper:
    def __init__(self, state, now):
        self.now = now
        self.keys = state.setdefault("dedup", {})
        cutoff = (now - timedelta(days=KEEP_DAYS)).isoformat()
        for k in [k for k, v in self.keys.items() if v.get("t", "") < cutoff]:
            del self.keys[k]

    def earlier(self, item):
        """Source name that already reported this item, or None."""
        for k in item_keys(item):
            if k in self.keys:
                return self.keys[k].get("s", "another source")
        return None

    def remember(self, items, source_name):
        t = self.now.isoformat(timespec="minutes")
        for item in items:
            for k in item_keys(item):
                self.keys.setdefault(k, {"t": t, "s": source_name})
