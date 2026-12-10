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
import scam_check  # noqa: E402

UTC = timezone.utc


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
        keep = ats_check.select(jobs, since=datetime(2026, 10, 1, tzinfo=UTC))
        self.assertEqual([j["url"] for j in keep], ["u1"])

    def test_lever_millisecond_timestamps(self):
        ms = int(datetime(2026, 10, 15, tzinfo=UTC).timestamp() * 1000)
        jobs = ats_check.normalize("lever", [
            {"text": "ML Engineer", "categories": {"location": "Remote"},
             "hostedUrl": "x", "createdAt": ms}])
        self.assertEqual(jobs[0]["date"].date().isoformat(), "2026-10-15")
        self.assertEqual(len(ats_check.select(jobs, since=datetime(2026, 10, 1, tzinfo=UTC))), 1)

    def test_greenhouse_updated_date_is_not_filtered(self):
        jobs = ats_check.normalize("greenhouse", {"jobs": [
            {"title": "Protocol Engineer", "location": {"name": "Remote"},
             "absolute_url": "g", "updated_at": "2026-01-01T00:00:00-05:00"}]})
        self.assertFalse(jobs[0]["date_is_posting"])
        self.assertEqual(len(ats_check.select(jobs, since=datetime(2026, 10, 1, tzinfo=UTC))), 1)

    def test_ai_titles_match_but_ai_sales_does_not(self):
        jobs = [dict(title=t, location="", url=t, date=None, date_is_posting=False)
                for t in ["Applied AI Engineer", "LLM Inference Engineer",
                          "AI Sales Lead", "Research Engineer, Evals"]]
        titles = [j["title"] for j in ats_check.select(jobs)]
        self.assertEqual(sorted(titles), ["Applied AI Engineer", "LLM Inference Engineer",
                                          "Research Engineer, Evals"])

    def test_default_profile_matches_engineering_titles(self):
        titles = ["Full Stack Engineer", "fullstack dev", "Back-End Developer", "AI Researcher",
                  "LLMs Engineer", "ML Ops", "Machine Learning Lead", "Smart Contract Auditor"]
        jobs = [dict(title=t, location="", url=t, date=None, date_is_posting=False) for t in titles]
        self.assertEqual(len(ats_check.select(jobs)), len(titles))

    def test_profile_drives_patterns(self):
        profile = {"tiers": [
            {"tier": 1, "titles": ["data entry", "data-entry"]},
            {"tier": 2, "titles": ["admin assistant"]},
            {"tier": 3, "titles": ["ai"]}], "exclude_titles": ["manager", "ai trainer"]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "p.json")
            path.write_text(json.dumps(profile))
            include, exclude = ats_check.load_profile(path)
        titles = ["Data Entry Clerk", "Data-Entry Specialist", "Remote Admin Assistant",
                  "Data Entry Manager", "AI Trainer", "Smart Contract Engineer", "Maid"]
        jobs = [dict(title=t, location="", url=t, date=None, date_is_posting=False) for t in titles]
        kept = [j["title"] for j in ats_check.select(jobs, pattern=include, exclude=exclude)]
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

    def test_bundled_profile_has_three_tiers(self):
        prof = json.loads(ats_check.DEFAULT_PROFILE.read_text())
        self.assertEqual([t["tier"] for t in prof["tiers"]], [1, 2, 3])
        self.assertTrue(all(t["titles"] and t["describe"] for t in prof["tiers"]))

    def test_bad_spec_returns_nonzero(self):
        self.assertEqual(ats_check.main(["nosuchboard:x"]), 1)

DATA_ENTRY = {"pay": {"unit": "hour", "min": 15, "max": 28},
              "scam_filter": {"max_duplicates": 3}}


def rules_for(profile=None):
    with tempfile.TemporaryDirectory() as d:
        path = None
        if profile is not None:
            path = Path(d, "p.json")
            path.write_text(json.dumps(profile))
        return scam_check.load_rules(path)


def verdicts(postings, profile=None):
    return [r["verdict"] for r in scam_check.check(postings, rules_for(profile))]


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
        self.assertEqual(verdicts(posts, DATA_ENTRY), ["review", "ok", "ok", "review", "review"])

    def test_pay_unit_conversion_into_norm_unit(self):
        # $90k a year is about $43/hr, far above a data entry norm of $15-28/hr
        self.assertEqual(verdicts([{"company": "A", "pay": "$90,000/yr"}], DATA_ENTRY), ["review"])
        self.assertEqual(verdicts([{"company": "A", "pay": "$90,000/yr"}]), ["ok"])

    def test_no_pay_check_without_profile_norm(self):
        self.assertEqual(verdicts([{"company": "A", "pay": "$1/hr"}], {"tiers": []}), ["ok"])

    def test_known_scam_company_and_domains_reject(self):
        posts = [{"company": "Rather Labs, Inc."}, {"company": "DeCruiz Labs"},
                 {"company": "Avail", "sender": "jobs@buildwithavail.xyz"},
                 {"company": "Alkemi", "url": "https://careers.alkemihubsai.com/x"},
                 {"company": "Sonic", "description": "email hr@sonictalent.xyz"},
                 {"company": "Avail", "url": "https://jobs.ashbyhq.com/avail"}]
        self.assertEqual(verdicts(posts), ["reject"] * 5 + ["ok"])

    def test_user_additions_extend_known_list(self):
        prof = {"scam_filter": {"known_companies": ["Shady Co"], "known_domains": ["shady.example"]}}
        self.assertEqual(verdicts([{"company": "Shady Co"},
                                   {"company": "X", "sender": "a@mail.shady.example"}], prof),
                         ["reject", "reject"])

    def test_near_duplicate_reposts_flag_the_group(self):
        titles = ["Data Entry Clerk", "Data Entry Clerk ", "Data Entry Clerk - Remote"]
        posts = [{"company": "Bulk Co", "title": t} for t in titles]
        posts.append({"company": "Bulk Co", "title": "Payroll Analyst"})
        posts.append({"company": "Other", "title": "Data Entry Clerk"})
        self.assertEqual(verdicts(posts), ["review", "review", "review", "ok", "ok"])

    def test_not_on_employer_board_and_payment_request_reject_together(self):
        post = {"company": "X", "on_employer_board": False,
                "description": "You will purchase equipment from our vendor first."}
        res = scam_check.check([post], rules_for())[0]
        self.assertEqual(res["verdict"], "reject")
        self.assertEqual(len(res["flags"]), 2)
        self.assertEqual(verdicts([{"company": "X", "on_employer_board": False}]), ["review"])
        self.assertEqual(verdicts([{"company": "X", "on_employer_board": None}]), ["ok"])

    def test_personal_data_request(self):
        post = {"company": "X", "description": "Send your bank account and SSN to start."}
        self.assertEqual(verdicts([post]), ["review"])

    def test_disabled_checks_and_reject_score(self):
        prof = {"scam_filter": {"disabled": ["not_on_employer_board"], "reject_score": 1}}
        self.assertEqual(verdicts([{"company": "X", "on_employer_board": False}], prof), ["ok"])
        prof = {"scam_filter": {"reject_score": 1}}
        self.assertEqual(verdicts([{"company": "X", "on_employer_board": False}], prof), ["reject"])

    def test_bundled_profile_and_known_list_load(self):
        rules = scam_check.load_rules(ats_check.DEFAULT_PROFILE)
        self.assertEqual(rules["pay"]["unit"], "year")
        self.assertIn("rather", rules["companies"])
        self.assertTrue(all(d in rules["notes"] for d in rules["domains"]))

    def test_cli_prints_one_json_line_per_posting(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "posts.json")
            path.write_text(json.dumps([{"company": "Rather Labs"}, {"company": "Fine Co"}]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(scam_check.main([str(path)]), 0)
        self.assertEqual([json.loads(l)["verdict"] for l in buf.getvalue().splitlines()],
                         ["reject", "ok"])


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
