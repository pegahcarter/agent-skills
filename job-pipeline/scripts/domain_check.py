#!/usr/bin/env python3
"""Check a website's domain: age and registrar (RDAP), DNS, HTTP and TLS.

Usage:
    domain_check.py HOST_OR_URL [...]   (a URL with a path also checks that exact page)

Prints one JSON object per host. Fields: host, domain (registered domain),
created, age_days, registrar, registrant_hidden, resolves, http_status,
final_host, redirects_offsite, tls_ok, tls_error, cert_age_days, unchecked.
A check that could not run (network blocked, RDAP has no record) is listed in
unchecked and leaves its fields null: it is neither a pass nor a fail.
scam_check.py --lookup turns these results into flags. Standard library only.
"""
import json
import socket
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
TWO_LABEL_SUFFIXES = {"co.uk", "org.uk", "ac.uk", "com.au", "net.au", "co.nz", "co.jp",
                      "com.br", "co.in", "com.sg", "com.mx", "co.za"}
# Applicant tracking hosts that legitimately serve many employers.
ATS_DOMAINS = {"ashbyhq.com", "greenhouse.io", "lever.co", "breezy.hr", "gem.com", "workable.com",
               "myworkdayjobs.com", "smartrecruiters.com", "icims.com", "bamboohr.com",
               "recruitee.com", "jobvite.com", "teamtailor.com", "rippling.com"}


def host_of(value):
    """Host from a URL, an email address or a bare host."""
    v = (value or "").strip().lower()
    if "@" in v and "://" not in v:
        v = v.rsplit("@", 1)[1]
    host = urlparse(v if "://" in v else "//" + v).hostname or ""
    return host.rstrip(".")


def registered_domain(host):
    """Last two labels, or three under a known two-label suffix. Approximation
    without the public suffix list."""
    labels = host.split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in TWO_LABEL_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_ats(host):
    return registered_domain(host) in ATS_DOMAINS


def _date(value):
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_rdap(data):
    """created, registrar and whether a registrant is named, from an RDAP domain record."""
    created = next((_date(e.get("eventDate")) for e in data.get("events", [])
                    if e.get("eventAction") == "registration"), None)
    registrar, registrant = None, False
    for ent in data.get("entities", []):
        roles = ent.get("roles", [])
        fn = next((v[3] for v in (ent.get("vcardArray") or [None, []])[1] if v[0] == "fn"), "")
        if "registrar" in roles and fn:
            registrar = fn
        if "registrant" in roles and fn and "redact" not in fn.lower() and "privacy" not in fn.lower():
            registrant = True
    return created, registrar, not registrant


def fetch_rdap(domain, timeout=15):
    req = urllib.request.Request(f"https://rdap.org/domain/{domain}",
                                 headers={"User-Agent": UA, "Accept": "application/rdap+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def resolve(host):
    try:
        return bool(socket.getaddrinfo(host, 443))
    except socket.gaierror:
        return False


def probe(host, url=None, timeout=15):
    """HTTPS request with certificate verification, to the full URL when one is
    given. Returns status, final host, TLS error and certificate start date.
    Sends no cookies and reads no body."""
    out = {"http_status": None, "final_host": None, "tls_error": None, "cert_start": None}
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, 443), timeout=timeout) as s, \
                ctx.wrap_socket(s, server_hostname=host) as t:
            out["cert_start"] = _date(datetime.strptime(
                t.getpeercert()["notBefore"], "%b %d %H:%M:%S %Y %Z").isoformat())
    except ssl.SSLError as e:
        out["tls_error"] = str(e)[:120]
        return out
    except OSError:
        return out
    req = urllib.request.Request(url or f"https://{host}/", headers={"User-Agent": UA}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out["http_status"], out["final_host"] = r.status, host_of(r.geturl())
    except urllib.error.HTTPError as e:
        out["http_status"], out["final_host"] = e.code, host_of(e.url)
    except (urllib.error.URLError, OSError):
        pass
    return out


def lookup(value, rdap=fetch_rdap, dns=resolve, http=probe, now=None):
    """Run every check for one host or URL. The three network functions can be replaced."""
    host = host_of(value)
    url = value if "://" in value and urlparse(value).path.strip("/") else None
    domain = registered_domain(host)
    now = now or datetime.now(timezone.utc)
    res = {"host": host, "domain": domain, "created": None, "age_days": None, "registrar": None,
           "registrant_hidden": None, "resolves": None, "http_status": None, "final_host": None,
           "redirects_offsite": None, "tls_ok": None, "tls_error": None, "cert_age_days": None,
           "unchecked": []}
    try:
        created, registrar, hidden = parse_rdap(rdap(domain))
        res["registrar"], res["registrant_hidden"] = registrar, hidden
        if created:
            res["created"], res["age_days"] = created.date().isoformat(), (now - created).days
        else:
            res["unchecked"].append("domain age")
    except (urllib.error.URLError, OSError, ValueError):
        res["unchecked"] += ["domain age", "registrar"]
    res["resolves"] = dns(host)
    if res["resolves"]:
        p = http(host, url) if url else http(host)
        res["http_status"], res["final_host"] = p["http_status"], p["final_host"]
        res["tls_error"], res["tls_ok"] = p["tls_error"], p["tls_error"] is None
        if p["cert_start"]:
            res["cert_age_days"] = (now - p["cert_start"]).days
        if p["final_host"]:
            res["redirects_offsite"] = registered_domain(p["final_host"]) != domain
        if p["http_status"] is None and p["tls_error"] is None:
            res["unchecked"].append("http")
    else:
        res["unchecked"] += ["http", "tls"]
    return res


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(__doc__)
        return 2
    for a in args:
        print(json.dumps(lookup(a)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
