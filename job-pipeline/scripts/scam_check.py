#!/usr/bin/env python3
"""Flag likely scam or spam postings before they reach the sheet.

Usage:
    scam_check.py [--profile FILE] [--known FILE] POSTINGS.json

POSTINGS.json is a list of objects. Every field is optional except company:
    company, title, pay (free text such as "$45/hr"), url, sender (email address),
    description, on_employer_board (true, false or null when not checked)

Prints one JSON object per posting: company, title, verdict, flags. Verdict is
"reject" (a known scam, or reject_score flags), "review" (any flag) or "ok".
Rules come from the role profile's "pay" and "scam_filter" objects
(schema/role-profile.md) and from profiles/known_scams.json. Standard library only.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from name_dedupe import normalize  # noqa: E402

PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"
DEFAULT_KNOWN = PROFILES_DIR / "known_scams.json"
HOURS_PER_YEAR = 2080
PER_YEAR = {"hour": HOURS_PER_YEAR, "day": 260, "week": 52, "month": 12, "year": 1}
DEFAULTS = {"max_factor": 1.5, "min_factor": 0.5, "max_duplicates": 3,
            "similarity": 0.85, "reject_score": 2, "disabled": [], "extra_payment_patterns": []}
PAYMENT_PATTERNS = [
    r"\b(pay|send|wire|deposit)\b[^.]{0,40}\b(fee|deposit|fees)\b",
    r"\b(purchase|buy)\b[^.]{0,30}\b(equipment|laptop|software|gift cards?)\b",
    r"\bcheck\b[^.]{0,30}\b(deposit|cash|advance)\b",
    r"\b(ssn|social security|bank account|routing number|passport|driver'?s licen[sc]e)\b",
    r"\b(whatsapp|telegram|signal)\b[^.]{0,30}\b(only|interview|contact|message)\b",
    r"\bcrypto(currency)? (wallet|payment)\b[^.]{0,30}\b(send|deposit|fee)\b",
]
HOST_RE = re.compile(r"(?:@|https?://|www\.|\b)([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,})\b", re.I)
MONEY_RE = re.compile(r"\$?\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?", re.I)
UNIT_RE = re.compile(r"(?:/|\bper\b|\ban?\b)\s*(hour|hr|day|week|wk|month|mo|year|yr|annum)|\b(hourly|daily|weekly|monthly|annual|annually|yearly)\b", re.I)
UNIT_WORDS = {"hr": "hour", "hourly": "hour", "daily": "day", "wk": "week", "weekly": "week",
              "mo": "month", "monthly": "month", "yr": "year", "annum": "year",
              "annual": "year", "annually": "year", "yearly": "year"}


def parse_pay(text):
    """Return (low, high, unit) from free text, or None. Unit is guessed from
    the size of the number when the text gives none."""
    if not text:
        return None
    nums = []
    for m in MONEY_RE.finditer(str(text)):
        v = float(m.group(1).replace(",", ""))
        nums.append(v * 1000 if m.group(2) else v)
    nums = [n for n in nums if n > 0]
    if not nums:
        return None
    u = UNIT_RE.search(str(text))
    word = (u.group(1) or u.group(2)).lower() if u else None
    unit = UNIT_WORDS.get(word, word) if word else ("hour" if max(nums) < 1000 else "year")
    return min(nums), max(nums), unit


def annualize(value, unit):
    return value * PER_YEAR[unit]


def load_rules(profile_path=None, known_path=DEFAULT_KNOWN):
    """Merge the profile's pay norm and scam_filter settings with the known list."""
    prof = json.loads(Path(profile_path).read_text(encoding="utf-8")) if profile_path else {}
    cfg = {**DEFAULTS, **prof.get("scam_filter", {})}
    known = json.loads(Path(known_path).read_text(encoding="utf-8"))
    companies = list(known.get("companies", [])) + list(cfg.get("known_companies", []))
    domains = list(known.get("domains", [])) + list(cfg.get("known_domains", []))
    return {
        "cfg": cfg,
        "pay": prof.get("pay"),
        "companies": {normalize(c): c for c in companies},
        "domains": [d.lower() for d in domains],
        "notes": known.get("notes", {}),
        "payment_re": re.compile("|".join(PAYMENT_PATTERNS + cfg["extra_payment_patterns"]), re.I),
    }


def _hosts(*texts):
    return {m.group(1).lower() for t in texts if t for m in HOST_RE.finditer(str(t))}


def _flag(code, severity, detail):
    return {"code": code, "severity": severity, "detail": detail}


def check_one(p, rules):
    """Flags for one posting. 'known' flags reject on their own; the rest score 1."""
    off, flags = set(rules["cfg"]["disabled"]), []
    if "known_scam" not in off:
        name = normalize(p.get("company", ""))
        if name in rules["companies"]:
            flags.append(_flag("known_scam", "known", f"company matches recorded scam {rules['companies'][name]!r}"))
        for h in sorted(_hosts(p.get("url"), p.get("sender"), p.get("description"))):
            for d in rules["domains"]:
                if h == d or h.endswith("." + d):
                    note = rules["notes"].get(d, "recorded scam domain")
                    flags.append(_flag("known_scam", "known", f"{h}: {note}"))
    if "pay_outlier" not in off:
        f = pay_flag(p.get("pay"), rules)
        if f:
            flags.append(f)
    if "not_on_employer_board" not in off and p.get("on_employer_board") is False:
        flags.append(_flag("not_on_employer_board", "score", "not found on the employer's own board"))
    if "payment_request" not in off:
        m = rules["payment_re"].search(" ".join(str(p.get(k) or "") for k in ("title", "description")))
        if m:
            flags.append(_flag("payment_request", "score", f"asks for money or personal data: {m.group(0)!r}"))
    return flags


def pay_flag(text, rules):
    """Compare stated pay with the profile's norm. Both are converted to the norm's unit."""
    norm, parsed = rules["pay"], parse_pay(text)
    if not norm or not parsed:
        return None
    lo, hi, unit = parsed
    scale = PER_YEAR[norm["unit"]]
    lo_n, hi_n = annualize(lo, unit) / scale, annualize(hi, unit) / scale
    cfg = rules["cfg"]
    if hi_n > norm["max"] * cfg["max_factor"]:
        return _flag("pay_outlier", "score", f"{text!r} is far above the role norm ({norm['min']:g}-{norm['max']:g} per {norm['unit']})")
    if lo_n < norm["min"] * cfg["min_factor"]:
        return _flag("pay_outlier", "score", f"{text!r} is far below the role norm ({norm['min']:g}-{norm['max']:g} per {norm['unit']})")
    return None


def _similar(a, b, threshold):
    """Titles match when one contains the other (a repost adding "- Remote") or the
    character ratio reaches the threshold."""
    a, b = " ".join(a.lower().split()), " ".join(b.lower().split())
    return bool(a and b and (a in b or b in a or SequenceMatcher(None, a, b).ratio() >= threshold))


def near_duplicates(postings, rules):
    """Indexes of postings in a group of max_duplicates or more near-identical
    titles from one company (reposts)."""
    cfg, groups, hits = rules["cfg"], defaultdict(list), {}
    for i, p in enumerate(postings):
        groups[normalize(p.get("company", ""))].append(i)
    for idx in groups.values():
        left = list(idx)
        while left:
            seed = left.pop(0)
            same = [seed] + [j for j in left if _similar(
                postings[seed].get("title", ""), postings[j].get("title", ""), cfg["similarity"])]
            left = [j for j in left if j not in same]
            if len(same) >= cfg["max_duplicates"]:
                for j in same:
                    hits[j] = len(same)
    return hits


def check(postings, rules):
    """Return a result dict per posting, in input order."""
    dupes = {} if "near_duplicates" in rules["cfg"]["disabled"] else near_duplicates(postings, rules)
    out = []
    for i, p in enumerate(postings):
        flags = check_one(p, rules)
        if i in dupes:
            flags.append(_flag("near_duplicates", "score", f"{dupes[i]} near-identical postings from this employer"))
        score = sum(f["severity"] == "score" for f in flags)
        known = any(f["severity"] == "known" for f in flags)
        verdict = "reject" if known or score >= rules["cfg"]["reject_score"] else "review" if flags else "ok"
        out.append({"company": p.get("company", ""), "title": p.get("title", ""),
                    "verdict": verdict, "flags": [f"{f['code']}: {f['detail']}" for f in flags]})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("postings", help="JSON file: a list of postings")
    ap.add_argument("--profile", help="role profile JSON with pay and scam_filter (optional)")
    ap.add_argument("--known", default=str(DEFAULT_KNOWN), help="known scams JSON")
    a = ap.parse_args(argv)
    postings = json.loads(Path(a.postings).read_text(encoding="utf-8"))
    results = check(postings, load_rules(a.profile, a.known))
    for r in results:
        print(json.dumps(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
