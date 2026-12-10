#!/usr/bin/env python3
"""Score postings for scam risk from 1 (looks legitimate) to 5 (almost certainly a scam).

Usage:
    scam_check.py [--profile FILE] [--known-company NAME]... [--known-domain DOMAIN]... POSTINGS.json

POSTINGS.json is a list of objects. Every field is optional except company:
    company, title, pay (free text such as "$45/hr"), url, sender (email address),
    description, apply_url, company_site (the employer's own site, from its board or search),
    on_employer_board (true, false or null when not checked),
    research_score (1-5, the agent's rating after looking the company up)

With --lookup it also checks the url, apply_url and sender domains live (domain_check.py): age,
DNS, HTTPS certificate, whether the page loads, and whether they match company_site, and
whether they resemble an older real domain (lookalike_domain).
The script scores what it can see in the posting (signal_score). It cannot look
a company up: the agent does that and passes its rating back as research_score,
which then replaces signal_score. Prints one JSON object per posting: company,
title, signal_score, score, verdict, flags. Verdict is "reject" (score 4 or 5),
"review" (3) or "ok" (1 or 2). Rules come from the role profile's "pay" and
"scam_filter" objects (schema/role-profile.md). --known-company and --known-domain add
earlier scam findings (from the sheet) to the profile's lists. Standard library only.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import domain_check  # noqa: E402
from name_dedupe import normalize  # noqa: E402

HOURS_PER_YEAR = 2080
PER_YEAR = {"hour": HOURS_PER_YEAR, "day": 260, "week": 52, "month": 12, "year": 1}
DEFAULTS = {"max_factor": 1.5, "min_factor": 0.5, "max_duplicates": 3,
            "similarity": 0.85, "young_domain_days": 365, "disabled": [], "extra_payment_patterns": [],
            "known_companies": [], "known_domains": []}
# Points added to a base score of 1 by each flag.
WEIGHTS = {"known_scam": 4, "payment_request": 3, "domain_mismatch": 3,
           "not_on_employer_board": 2, "domain_young": 2, "domain_unresolved": 2,
           "tls_invalid": 2, "pay_outlier": 1, "near_duplicates": 1, "link_error": 1,
           "redirects_offsite": 1, "lookalike_domain": 3}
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


def load_rules(profile_path=None, known_companies=(), known_domains=()):
    """Read the profile's pay norm and scam_filter settings. The known lists add to
    the profile's own."""
    prof = json.loads(Path(profile_path).read_text(encoding="utf-8")) if profile_path else {}
    cfg = {**DEFAULTS, **prof.get("scam_filter", {})}
    cfg["known_companies"] = list(cfg["known_companies"]) + list(known_companies)
    cfg["known_domains"] = list(cfg["known_domains"]) + list(known_domains)
    return {
        "cfg": cfg,
        "pay": prof.get("pay"),
        "companies": {normalize(c): c for c in cfg["known_companies"]},
        "domains": [d.lower() for d in cfg["known_domains"]],
        "payment_re": re.compile("|".join(PAYMENT_PATTERNS + cfg["extra_payment_patterns"]), re.I),
    }


def _hosts(*texts):
    return {m.group(1).lower() for t in texts if t for m in HOST_RE.finditer(str(t))}


def _flag(code, detail):
    return {"code": code, "detail": detail}


def check_one(p, rules, lookup=None):
    """Flags for one posting."""
    off, flags = set(rules["cfg"]["disabled"]), []
    if "known_scam" not in off:
        name = normalize(p.get("company", ""))
        if name in rules["companies"]:
            flags.append(_flag("known_scam", f"company is on the user's scam list ({rules['companies'][name]!r})"))
        for h in sorted(_hosts(p.get("url"), p.get("sender"), p.get("description"))):
            for d in rules["domains"]:
                if h == d or h.endswith("." + d):
                    flags.append(_flag("known_scam", f"{h} is on the user's scam domain list"))
    if lookup:
        flags += [f for f in domain_flags(p, rules, lookup) if f["code"] not in off]
    if "pay_outlier" not in off:
        f = pay_flag(p.get("pay"), rules)
        if f:
            flags.append(f)
    if "not_on_employer_board" not in off and p.get("on_employer_board") is False:
        flags.append(_flag("not_on_employer_board", "not found on the employer's own board"))
    if "payment_request" not in off:
        m = rules["payment_re"].search(" ".join(str(p.get(k) or "") for k in ("title", "description")))
        if m:
            flags.append(_flag("payment_request", f"asks for money or personal data: {m.group(0)!r}"))
    return flags


def domain_flags(p, rules, lookup):
    """Flags from live domain checks of the posting's url, apply_url and sender, and
    from comparing them with the employer's own site (company_site). A check that
    could not run adds no flag."""
    flags, own = [], domain_check.registered_domain(domain_check.host_of(p.get("company_site")))
    seen = set()
    for field in ("url", "apply_url", "sender"):
        value = p.get(field)
        host = domain_check.host_of(value)
        if not host or host in seen:
            continue
        seen.add(host)
        if domain_check.is_ats(host):
            continue
        dom = domain_check.registered_domain(host)
        if own and dom != own and field != "url":
            flags.append(_flag("domain_mismatch", f"{field} {host} is not the employer's site ({own})"))
        r = lookup(value, company=p.get("company"), known=rules["domains"])
        if r["resolves"] is False:
            flags.append(_flag("domain_unresolved", f"{host} does not resolve"))
            continue
        if r["age_days"] is not None and r["age_days"] < rules["cfg"]["young_domain_days"]:
            flags.append(_flag("domain_young", f"{dom} registered {r['created']} ({r['age_days']} days ago)"))
        if r["tls_ok"] is False:
            flags.append(_flag("tls_invalid", f"{host}: {r['tls_error']}"))
        if r["http_status"] is not None and r["http_status"] >= 400 and field != "sender":
            flags.append(_flag("link_error", f"{value} returned HTTP {r['http_status']}"))
        for hit in r.get("lookalikes", []):
            if own and domain_check.registered_domain(hit["domain"]) == own:
                names = f"the employer's own site {own}"
            elif own:
                continue
            else:
                names = hit["domain"] + (f" (registered {hit['created']})" if hit["created"] else "")
            flags.append(_flag("lookalike_domain", f"{dom} resembles {names}"))
            break
        if r["redirects_offsite"]:
            flags.append(_flag("redirects_offsite", f"{host} redirects to {r['final_host']}"))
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
        return _flag("pay_outlier", f"{text!r} is far above the role norm ({norm['min']:g}-{norm['max']:g} per {norm['unit']})")
    if lo_n < norm["min"] * cfg["min_factor"]:
        return _flag("pay_outlier", f"{text!r} is far below the role norm ({norm['min']:g}-{norm['max']:g} per {norm['unit']})")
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


def check(postings, rules, lookup=None):
    """Return a result dict per posting, in input order. lookup is a function
    from a url, host or email to domain_check.lookup's result; None skips the
    live domain checks."""
    dupes = {} if "near_duplicates" in rules["cfg"]["disabled"] else near_duplicates(postings, rules)
    out = []
    for i, p in enumerate(postings):
        flags = check_one(p, rules, lookup)
        if i in dupes:
            flags.append(_flag("near_duplicates", f"{dupes[i]} near-identical postings from this employer"))
        signal = min(5, 1 + sum(WEIGHTS[f["code"]] for f in flags))
        score = p.get("research_score") or signal
        if score not in (1, 2, 3, 4, 5):
            raise ValueError(f"{p.get('company')}: research_score must be 1 to 5, got {score!r}")
        verdict = "reject" if score >= 4 else "review" if score == 3 else "ok"
        out.append({"company": p.get("company", ""), "title": p.get("title", ""),
                    "signal_score": signal, "score": score, "verdict": verdict, "flags": [f"{f['code']}: {f['detail']}" for f in flags]})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("postings", help="JSON file: a list of postings")
    ap.add_argument("--profile", help="role profile JSON with pay and scam_filter (optional)")
    ap.add_argument("--lookup", action="store_true",
                    help="check each posting's url, apply_url and sender domain live (RDAP, DNS, HTTP, TLS)")
    ap.add_argument("--known-company", action="append", default=[], metavar="NAME",
                    help="company previously found to be a scam (repeatable)")
    ap.add_argument("--known-domain", action="append", default=[], metavar="DOMAIN",
                    help="domain previously found to be a scam (repeatable)")
    a = ap.parse_args(argv)
    postings = json.loads(Path(a.postings).read_text(encoding="utf-8"))
    cache = {}

    def lookup(value, company=None, known=()):
        host = domain_check.host_of(value)
        key = (value if "://" in value and urlparse(value).path.strip("/") else host, company)
        if key not in cache:
            cache[key] = domain_check.lookup(value, company=company, known=known)
        return cache[key]

    rules = load_rules(a.profile, a.known_company, a.known_domain)
    results = check(postings, rules, lookup if a.lookup else None)
    for r in results:
        print(json.dumps(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
