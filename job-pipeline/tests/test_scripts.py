import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ats_check  # noqa: E402
import name_dedupe  # noqa: E402
import domain_check  # noqa: E402
import scam_check  # noqa: E402

UTC = timezone.utc

ENG = {"tiers": [
    {"tier": 1, "titles": ["smart contract", "protocol"]},
    {"tier": 2, "titles": ["ai", "ml", "machine learning", "llm", "inference", "evals",
                           "research engineer", "backend", "back-end", "full-stack"]},
    {"tier": 3, "titles": ["engineer", "developer"]}],
    "exclude_titles": ["manager", "director", "sales", "intern", "junior"]}


def patterns(profile):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d, "p.json")
        path.write_text(json.dumps(profile))
        return ats_check.load_profile(path)


INC, EXC = patterns(ENG)


class AtsCheck(unittest.TestCase):
    def test_ashby_filters_by_title_and_date(self):
        data = {"jobs": [
            {"title": "Senior Smart Contract Engineer", "location": "Remote US",
             "jobUrl": "u1", "publishedAt": "2026-10-20T10:00:00.000Z"},
            {"title": "Backend Engineer", "location": "Remote",
             "jobUrl": "u2", "publishedAt": "2026-09-01T10:00:00.000Z"},
            {"title": "Engineering Manager", "location": "Remote",
             "jobUrl": "u3", "publishedAt": "2026-10-25T10:00:00.000Z"},
            {"title": "Account Executive", "location": "NYC",
             "jobUrl": "u4", "publishedAt": "2026-10-25T10:00:00.000Z"},
        ]}
        jobs = ats_check.normalize("ashby", data)
        keep = ats_check.select(jobs, INC, datetime(2026, 10, 1, tzinfo=UTC), EXC)
        self.assertEqual([j["url"] for j in keep], ["u1"])

    def test_lever_millisecond_timestamps(self):
        ms = int(datetime(2026, 10, 15, tzinfo=UTC).timestamp() * 1000)
        jobs = ats_check.normalize("lever", [
            {"text": "ML Engineer", "categories": {"location": "Remote"},
             "hostedUrl": "x", "createdAt": ms}])
        self.assertEqual(jobs[0]["date"].date().isoformat(), "2026-10-15")
        self.assertEqual(len(ats_check.select(jobs, INC, datetime(2026, 10, 1, tzinfo=UTC), EXC)), 1)

    def test_greenhouse_updated_date_is_not_filtered(self):
        jobs = ats_check.normalize("greenhouse", {"jobs": [
            {"title": "Protocol Engineer", "location": {"name": "Remote"},
             "absolute_url": "g", "updated_at": "2026-01-01T00:00:00-05:00"}]})
        self.assertFalse(jobs[0]["date_is_posting"])
        self.assertEqual(len(ats_check.select(jobs, INC, datetime(2026, 10, 1, tzinfo=UTC), EXC)), 1)

    def test_ai_titles_match_but_ai_sales_does_not(self):
        jobs = [dict(title=t, location="", url=t, date=None, date_is_posting=False)
                for t in ["Applied AI Engineer", "LLM Inference Engineer",
                          "AI Sales Lead", "Research Engineer, Evals"]]
        titles = [j["title"] for j in ats_check.select(jobs, INC, exclude=EXC)]
        self.assertEqual(sorted(titles), ["Applied AI Engineer", "LLM Inference Engineer",
                                          "Research Engineer, Evals"])

    def test_term_variants(self):
        titles = ["Full Stack Engineer", "fullstack dev", "Back-End Developer", "AI Researcher",
                  "LLMs Engineer", "ML Ops", "Machine-Learning Lead"]
        jobs = [dict(title=t, location="", url=t, date=None, date_is_posting=False) for t in titles]
        self.assertEqual(len(ats_check.select(jobs, INC, exclude=EXC)), len(titles))

    def test_profile_drives_patterns(self):
        profile = {"tiers": [
            {"tier": 1, "titles": ["data entry", "data-entry"]},
            {"tier": 2, "titles": ["admin assistant"]},
            {"tier": 3, "titles": ["ai"]}], "exclude_titles": ["manager", "ai trainer"]}
        include, exclude = patterns(profile)
        titles = ["Data Entry Clerk", "Data-Entry Specialist", "Remote Admin Assistant",
                  "Data Entry Manager", "AI Trainer", "Smart Contract Engineer", "Maid"]
        jobs = [dict(title=t, location="", url=t, date=None, date_is_posting=False) for t in titles]
        kept = [j["title"] for j in ats_check.select(jobs, include, exclude=exclude)]
        self.assertEqual(kept, ["Data Entry Clerk", "Data-Entry Specialist", "Remote Admin Assistant"])

    def test_profile_without_exclusions_or_terms(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "p.json")
            path.write_text(json.dumps({"tiers": [{"tier": 1, "titles": ["cashier"]}]}))
            include, exclude = ats_check.load_profile(path)
            self.assertIsNone(__import__("re").search(exclude, "cashier manager"))
            path.write_text(json.dumps({"tiers": [{"tier": 1, "titles": []}]}))
            with self.assertRaises(ValueError):
                ats_check.load_profile(path)

    def test_profile_or_pattern_required(self):
        with self.assertRaises(SystemExit):
            ats_check.main(["ashby:x"])
        with self.assertRaises(SystemExit):
            ats_check.main(["--profile", "p.json", "--pattern", "x", "ashby:x"])

    def test_bad_spec_returns_nonzero(self):
        self.assertEqual(ats_check.main(["--pattern", "x", "nosuchboard:x"]), 1)

DATA_ENTRY = {"pay": {"unit": "hour", "min": 15, "max": 28},
              "scam_filter": {"max_duplicates": 3}}


def rules_for(profile=None):
    with tempfile.TemporaryDirectory() as d:
        path = None
        if profile is not None:
            path = Path(d, "p.json")
            path.write_text(json.dumps(profile))
        return scam_check.load_rules(path)


def scores(postings, profile=None):
    return [r["signal_score"] for r in scam_check.check(postings, rules_for(profile))]


class ScamCheck(unittest.TestCase):
    def test_parse_pay_units_and_ranges(self):
        self.assertEqual(scam_check.parse_pay("$45/hr"), (45, 45, "hour"))
        self.assertEqual(scam_check.parse_pay("$80k - $120k a year"), (80000, 120000, "year"))
        self.assertEqual(scam_check.parse_pay("$5,000 per month"), (5000, 5000, "month"))
        self.assertEqual(scam_check.parse_pay("$120,000"), (120000, 120000, "year"))
        self.assertIsNone(scam_check.parse_pay("competitive"))

    def test_pay_checked_against_role_norm(self):
        posts = [{"company": "A", "pay": "$45/hr"}, {"company": "B", "pay": "$22/hr"},
                 {"company": "C", "pay": "$40,000 a year"}, {"company": "D", "pay": "$5/hr"},
                 {"company": "E", "pay": "$250,000/yr"}]
        res = scam_check.check(posts, rules_for(DATA_ENTRY))
        self.assertEqual([r["signal_score"] for r in res], [2, 1, 1, 2, 2])
        self.assertTrue(res[0]["flags"][0].startswith("pay_outlier"))

    def test_pay_unit_conversion_into_norm_unit(self):
        # $90k a year is about $43/hr, far above a data entry norm of $15-28/hr
        self.assertEqual(scores([{"company": "A", "pay": "$90,000/yr"}], DATA_ENTRY), [2])
        self.assertEqual(scores([{"company": "A", "pay": "$90,000/yr"}]), [1])

    def test_no_pay_check_without_profile_norm(self):
        self.assertEqual(scores([{"company": "A", "pay": "$1/hr"}], {"tiers": []}), [1])

    def test_no_company_is_flagged_by_default(self):
        self.assertEqual(scores([{"company": "Acme Labs", "sender": "a@acme.example"}]), [1])

    def test_user_scam_list_flags_company_and_domains(self):
        prof = {"scam_filter": {"known_companies": ["Shady Co"], "known_domains": ["shady.example"]}}
        posts = [{"company": "Shady Co, Inc."}, {"company": "X", "sender": "a@mail.shady.example"},
                 {"company": "Y", "url": "https://jobs.ashbyhq.com/y"}]
        self.assertEqual(scores(posts, prof), [5, 5, 1])

    def test_near_duplicate_reposts_flag_the_group(self):
        titles = ["Data Entry Clerk", "Data Entry Clerk ", "Data Entry Clerk - Remote"]
        posts = [{"company": "Bulk Co", "title": t} for t in titles]
        posts.append({"company": "Bulk Co", "title": "Payroll Analyst"})
        posts.append({"company": "Other", "title": "Data Entry Clerk"})
        self.assertEqual(scores(posts), [2, 2, 2, 1, 1])

    def test_not_on_employer_board_and_payment_request(self):
        self.assertEqual(scores([{"company": "X", "on_employer_board": False}]), [3])
        self.assertEqual(scores([{"company": "X", "on_employer_board": None}]), [1])
        post = {"company": "X", "on_employer_board": False,
                "description": "You will purchase equipment from our vendor first."}
        res = scam_check.check([post], rules_for())[0]
        self.assertEqual((res["signal_score"], res["verdict"], len(res["flags"])), (5, "reject", 2))
        post = {"company": "X", "description": "Send your bank account and SSN to start."}
        self.assertEqual(scores([post]), [4])

    def test_research_score_replaces_signal_score(self):
        post = {"company": "X", "on_employer_board": False, "research_score": 1}
        res = scam_check.check([post], rules_for())[0]
        self.assertEqual((res["signal_score"], res["score"], res["verdict"]), (3, 1, "ok"))
        post = {"company": "X", "research_score": 4}
        self.assertEqual(scam_check.check([post], rules_for())[0]["verdict"], "reject")
        with self.assertRaises(ValueError):
            scam_check.check([{"company": "X", "research_score": 7}], rules_for())

    def test_verdict_bands(self):
        res = [scam_check.check([{"company": "X", "research_score": n}], rules_for())[0]["verdict"]
               for n in (1, 2, 3, 4, 5)]
        self.assertEqual(res, ["ok", "ok", "review", "reject", "reject"])

    def test_disabled_checks(self):
        prof = {"scam_filter": {"disabled": ["not_on_employer_board"]}}
        self.assertEqual(scores([{"company": "X", "on_employer_board": False}], prof), [1])

    def test_pay_and_settings_load_from_profile(self):
        rules = rules_for({**DATA_ENTRY, "scam_filter": {"max_duplicates": 5}})
        self.assertEqual(rules["pay"], DATA_ENTRY["pay"])
        self.assertEqual(rules["cfg"]["max_duplicates"], 5)
        self.assertEqual(rules["cfg"]["similarity"], 0.85)

    def test_no_profile_uses_defaults_and_no_pay_norm(self):
        rules = scam_check.load_rules()
        self.assertIsNone(rules["pay"])
        self.assertEqual(rules["cfg"]["max_duplicates"], 3)

    def test_cli_known_options_add_earlier_findings(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "posts.json")
            path.write_text(json.dumps([{"company": "Old Scam Inc"},
                                        {"company": "B", "sender": "x@lookalike.example"},
                                        {"company": "C"}]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                scam_check.main(["--known-company", "Old Scam", "--known-domain",
                                 "lookalike.example", str(path)])
        self.assertEqual([json.loads(l)["signal_score"] for l in buf.getvalue().splitlines()],
                         [5, 5, 1])

    def test_cli_prints_one_json_line_per_posting(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "posts.json")
            path.write_text(json.dumps([{"company": "A", "research_score": 5}, {"company": "B"}]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(scam_check.main([str(path)]), 0)
        self.assertEqual([json.loads(l)["verdict"] for l in buf.getvalue().splitlines()],
                         ["reject", "ok"])


NOW = datetime(2026, 12, 10, tzinfo=UTC)


def fake_lookup(**fields):
    """A domain_check.lookup stand-in returning a clean result updated with fields."""
    base = {"host": "", "domain": "", "created": "2015-01-01", "age_days": 4000, "registrar": "R",
            "registrant_hidden": True, "resolves": True, "http_status": 200, "final_host": None,
            "redirects_offsite": False, "tls_ok": True, "tls_error": None, "cert_age_days": 30,
            "lookalikes": [], "unchecked": []}
    return lambda value, **kw: {**base, **fields}


class DomainCheck(unittest.TestCase):
    RDAP = {"events": [{"eventAction": "registration", "eventDate": "2026-11-10T00:00:00Z"}],
            "entities": [{"roles": ["registrar"], "vcardArray": ["vcard", [["fn", {}, "text", "Namecheap"]]]},
                         {"roles": ["registrant"], "vcardArray": ["vcard", [["fn", {}, "text", "REDACTED FOR PRIVACY"]]]}]}

    def test_host_and_registered_domain(self):
        self.assertEqual(domain_check.host_of("https://Jobs.Example.co.uk/a?b=1"), "jobs.example.co.uk")
        self.assertEqual(domain_check.host_of("Ann <ann@mail.acme.io>".split("<")[1].strip(">")), "mail.acme.io")
        self.assertEqual(domain_check.registered_domain("jobs.example.co.uk"), "example.co.uk")
        self.assertEqual(domain_check.registered_domain("careers.acme.io"), "acme.io")
        self.assertTrue(domain_check.is_ats("boards.greenhouse.io"))

    def test_parse_rdap(self):
        created, registrar, hidden = domain_check.parse_rdap(self.RDAP)
        self.assertEqual((created.date().isoformat(), registrar, hidden), ("2026-11-10", "Namecheap", True))

    def test_lookup_combines_checks(self):
        res = domain_check.lookup(
            "https://www.acme-careers.example/jobs/1", rdap=lambda d: self.RDAP, dns=lambda h: True,
            http=lambda h, u=None: {"http_status": 200, "final_host": "other.example", "tls_error": None,
                                    "cert_start": datetime(2026, 12, 1, tzinfo=UTC)}, now=NOW)
        self.assertEqual((res["domain"], res["age_days"], res["registrar"]),
                         ("acme-careers.example", 30, "Namecheap"))
        self.assertEqual((res["redirects_offsite"], res["tls_ok"], res["cert_age_days"]), (True, True, 9))

    def test_unresolved_host_and_rdap_failure_are_unchecked_not_failed(self):
        def no_rdap(d):
            raise OSError("blocked")
        res = domain_check.lookup("gone.example", rdap=no_rdap, dns=lambda h: False, now=NOW)
        self.assertIs(res["resolves"], False)
        self.assertIsNone(res["age_days"])
        self.assertEqual(res["unchecked"], ["domain age", "registrar", "http", "tls"])


class Lookalikes(unittest.TestCase):
    def test_candidates_cover_common_copy_patterns(self):
        cands = domain_check.lookalike_candidates("acme-talent.xyz", "Acme Labs")
        for expected in ("acme.com", "acme.io", "acmelabs.com", "acme-talent.com"):
            self.assertIn(expected, cands)
        self.assertNotIn("acme-talent.xyz", cands)
        self.assertIn("microsoft.com", domain_check.lookalike_candidates("rnicrosoft.com"))
        self.assertIn("exmple.com", domain_check.lookalike_candidates("example.com"))
        self.assertLessEqual(len(cands), 120)

    def test_known_domains_within_edit_distance_come_first(self):
        cands = domain_check.lookalike_candidates("hubsai.net", known=["hubs-ai.com", "unrelated.org"])
        self.assertEqual(cands[0], "hubs-ai.com")
        self.assertNotIn("unrelated.org", cands)

    def test_find_lookalikes_returns_existing_domains_with_age(self):
        rdap = lambda d: {"events": [{"eventAction": "registration", "eventDate": "2015-01-01T00:00:00Z"}]}
        hits = domain_check.find_lookalikes("acme-talent.xyz", "Acme", rdap=rdap,
                                            dns=lambda h: h == "acme.com", now=NOW)
        self.assertEqual([(h["domain"], h["created"]) for h in hits], [("acme.com", "2015-01-01")])

    def test_rdap_failure_is_tried_once(self):
        calls = []

        def rdap(d):
            calls.append(d)
            raise OSError("blocked")
        hits = domain_check.find_lookalikes("acme-talent.xyz", "Acme", rdap=rdap,
                                            dns=lambda h: h.startswith("acme."), now=NOW)
        self.assertEqual(len(calls), 1)
        self.assertGreater(len(hits), 1)
        self.assertIsNone(hits[0]["age_days"])

    def test_only_older_lookalikes_survive_lookup(self):
        def rdap(d):
            year = "2010" if d == "acme.com" else "2026"
            return {"events": [{"eventAction": "registration", "eventDate": f"{year}-06-01T00:00:00Z"}]}
        res = domain_check.lookup("https://acme-talent.xyz/x", rdap=rdap,
                                  dns=lambda h: h in ("acme.com", "acme.io", "acme-talent.xyz"),
                                  http=lambda h, u=None: {"http_status": 200, "final_host": h,
                                                          "tls_error": None, "cert_start": None},
                                  now=NOW, company="Acme")
        self.assertEqual([h["domain"] for h in res["lookalikes"]], ["acme.com"])


class ScamLookup(unittest.TestCase):
    def test_lookalike_flag_names_the_original(self):
        hit = {"domain": "acme.com", "created": "2010-06-01", "age_days": 6000}
        names, res = self.flags({"company": "Acme", "url": "https://acme-talent.xyz"}, lookalikes=[hit])
        self.assertEqual(names, ["lookalike_domain"])
        self.assertIn("acme.com", res["flags"][0])
        self.assertEqual(res["signal_score"], 4)

    def test_lookalike_matching_employer_site_is_named_as_such(self):
        hit = {"domain": "acme.com", "created": None, "age_days": None}
        post = {"company": "Acme", "company_site": "https://acme.com", "url": "https://acme-talent.xyz"}
        res = scam_check.check([post], rules_for(), lookup=fake_lookup(lookalikes=[hit]))[0]
        self.assertIn("the employer's own site acme.com", " ".join(res["flags"]))
        other = {"company": "Acme", "company_site": "https://real.example", "url": "https://acme-talent.xyz"}
        res = scam_check.check([other], rules_for(), lookup=fake_lookup(lookalikes=[hit]))[0]
        self.assertNotIn("lookalike_domain", " ".join(res["flags"]))

    def flags(self, post, **fields):
        res = scam_check.check([post], rules_for(), lookup=fake_lookup(**fields))[0]
        return [f.split(":")[0] for f in res["flags"]], res

    def test_clean_domain_adds_nothing(self):
        self.assertEqual(self.flags({"company": "A", "url": "https://acme.example/jobs/1"})[0], [])

    def test_young_unresolved_tls_and_error_flags(self):
        self.assertEqual(self.flags({"company": "A", "url": "https://x.example"}, age_days=22)[0], ["domain_young"])
        self.assertEqual(self.flags({"company": "A", "url": "https://x.example"}, resolves=False)[0],
                         ["domain_unresolved"])
        self.assertEqual(self.flags({"company": "A", "url": "https://x.example"},
                                    tls_ok=False, tls_error="bad cert")[0], ["tls_invalid"])
        self.assertEqual(self.flags({"company": "A", "url": "https://x.example/job"}, http_status=404)[0],
                         ["link_error"])
        self.assertEqual(self.flags({"company": "A", "url": "https://x.example"},
                                    redirects_offsite=True, final_host="y.example")[0], ["redirects_offsite"])

    def test_unchecked_age_adds_no_flag(self):
        self.assertEqual(self.flags({"company": "A", "url": "https://x.example"}, age_days=None)[0], [])

    def test_young_apply_domain_plus_mismatch_rejects(self):
        post = {"company": "A", "company_site": "https://acme.example",
                "apply_url": "https://acme-jobs.example/apply", "sender": "hr@acme-jobs.example"}
        names, res = self.flags(post, age_days=20)
        self.assertEqual(names.count("domain_mismatch"), 1)  # same host is checked once
        self.assertEqual((res["signal_score"], res["verdict"]), (5, "reject"))

    def test_ats_hosts_are_skipped_and_do_not_mismatch(self):
        post = {"company": "A", "company_site": "https://acme.example",
                "apply_url": "https://boards.greenhouse.io/acme/jobs/1"}
        self.assertEqual(self.flags(post, age_days=3, resolves=False)[0], [])

    def test_no_lookup_means_no_domain_flags(self):
        post = {"company": "A", "url": "https://x.example", "company_site": "https://acme.example",
                "apply_url": "https://elsewhere.example"}
        self.assertEqual(scores([post]), [1])

    def test_young_threshold_from_profile(self):
        res = scam_check.check([{"company": "A", "url": "https://x.example"}],
                               rules_for({"scam_filter": {"young_domain_days": 10}}),
                               lookup=fake_lookup(age_days=22))[0]
        self.assertEqual(res["flags"], [])


class NameDedupe(unittest.TestCase):
    def test_suffixes_and_parentheses(self):
        self.assertEqual(name_dedupe.normalize("Acme Labs, Inc."), "acme")
        self.assertEqual(name_dedupe.cell_keys("Widget (Widget Protocol)"), {"widget"})

    def test_check_against_csv_tabs(self):
        with tempfile.TemporaryDirectory() as d:
            p1, p2 = Path(d, "Shortlist.csv"), Path(d, "DeadEnds.csv")
            with open(p1, "w", newline="") as f:
                csv.writer(f).writerows([["Tier", "Company"], ["1", "Acme Labs"]])
            with open(p2, "w", newline="") as f:
                csv.writer(f).writerows([["Company"], ["Globex (Globex Finance)"]])
            new, found = name_dedupe.check(["ACME", "Globex", "Initech"],
                                           name_dedupe.index_tabs([p1, p2]))
            self.assertEqual([n for n, _ in new], ["Initech"])
            self.assertEqual(dict(found), {"ACME": ["Shortlist.csv"], "Globex": ["DeadEnds.csv"]})


if __name__ == "__main__":
    unittest.main()
