# Role profile

`role_profile.json` records what the user is looking for. Role setup
(`prompts/role-setup.md`) writes it. Everything role-specific comes from it:
the title patterns in `scripts/ats_check.py`, the scope and tier text in the
data refresh prompt, and the choice of sources in the user's `catalog.md`.
There is no default profile: `scripts/ats_check.py` needs `--profile` (or an
explicit `--pattern`).

```json
{
  "name": "short label",
  "summary": "one line: the role(s) and the kind of employer",
  "tiers": [
    {"tier": 1, "fit": "first degree",  "describe": "...", "titles": ["..."]},
    {"tier": 2, "fit": "second degree", "describe": "...", "titles": ["..."]},
    {"tier": 3, "fit": "third degree",  "describe": "...", "titles": ["..."]}
  ],
  "exclude_titles": ["manager", "..."],
  "pay": {"unit": "year", "min": 90000, "max": 300000},
  "scam_filter": {"max_duplicates": 3},
  "queries": ["search phrases for aggregator APIs"]
}
```

| Field | Meaning |
|---|---|
| `tiers[].describe` | The rule for the tier, in words, including the employer type if it matters. Becomes `{{TIER_RULES}}`. |
| `tiers[].titles` | Title words that mark a role as a candidate for the tier. `ats_check.py` keeps a title that contains any term from any tier. |
| `exclude_titles` | Title words that drop a role, such as seniority or functions the user does not want. |
| `queries` | Phrases for aggregator search APIs and category lists. |
| `pay` | Optional. Normal pay for the role: `unit` (`hour`, `day`, `week`, `month` or `year`), `min` and `max`. `scripts/scam_check.py` compares a posting's stated pay with it after converting units. Leave it out to skip the pay check. |
| `scam_filter` | Optional settings for `scripts/scam_check.py`, all with defaults. See below. |

Rules for title terms:

- Match is case-insensitive and by substring. Spaces and hyphens in a term
  match each other or nothing, so `full-stack` matches "Full Stack" and
  "Fullstack".
- A term of one or two letters (`ai`, `ml`) matches whole words only.
- Tier 1 is the closest fit. A title term only nominates a role. The tier
  itself comes from `describe`, which may depend on the employer, so the agent
  reads the description and the company before assigning it.
- Every tier needs at least one title term. Exclusions are optional.

## Scam filter

Scam risk is rated 1 to 5: 1 looks legitimate, 3 is uncertain, 5 is almost
certainly a scam. Scores 1 and 2 are `ok`, 3 is `review`, 4 and 5 are `reject`.
Two steps produce the rating.

1. `scripts/scam_check.py` scores what the posting itself shows (`signal_score`,
   a base of 1 plus the points below, capped at 5).
2. The agent looks the company up on the web (`prompts/data-refresh.md`, SCAM
   FILTER) with the checks and rubric in `schema/scam-rating.md`, and passes its
   own 1 to 5 rating back as `research_score`. When present, it replaces the
   signal score, so research can raise or lower it.

| Check | Adds points when | Points |
|---|---|---|
| `known_scam` | the company name, or a domain in its url, sender or text, is in the profile's `known_companies` or `known_domains` | 4 |
| `payment_request` | the title or text asks for a fee, equipment purchase, check deposit, bank or ID details, or chat-app-only contact | 3 |
| `not_on_employer_board` | the agent set `on_employer_board` to `false` after checking | 2 |
| `domain_mismatch` | with `--lookup`, the apply link or sender domain is not the employer's own site (`company_site`) and not an applicant tracking host | 3 |
| `lookalike_domain` | with `--lookup`, the domain resembles an older, existing domain (see Lookalike search below), and that domain is the employer's own site or no employer site was given | 3 |
| `domain_young` | with `--lookup`, a posting, apply or sender domain was registered less than `young_domain_days` ago | 2 |
| `domain_unresolved` | with `--lookup`, the domain has no DNS record | 2 |
| `tls_invalid` | with `--lookup`, the HTTPS certificate fails verification | 2 |
| `link_error` | with `--lookup`, the posting or apply link returns an HTTP error | 1 |
| `redirects_offsite` | with `--lookup`, the site redirects to a different domain | 1 |
| `pay_outlier` | stated pay, converted to the `pay.unit`, is above `pay.max * max_factor` or below `pay.min * min_factor` | 1 |
| `near_duplicates` | `max_duplicates` or more postings from one employer have near-identical titles | 1 |

No company is on a built-in scam list. Scammers change names, and companies
close, so a name alone says nothing without a current lookup. The data refresh
agent reads the user's earlier scam findings from the sheet (Dead Ends, the
Recruiters Ignore section) each run and passes them to the script with
`--known-company` and `--known-domain`; they are strong evidence, then
re-checked. Put a company or domain in the profile's `known_companies` or
`known_domains` to flag it on every run.

`scam_filter` keys, with defaults: `max_factor` 1.5, `min_factor` 0.5,
`max_duplicates` 3, `young_domain_days` 365, `similarity` 0.85 (titles also match when one contains the
other), `disabled` (check names to turn off), `known_companies`,
`known_domains` and `extra_payment_patterns` (regexes).

The pay norm depends on the role, so set it from role setup. A $45 an hour
data entry posting is far outside a $15 to $28 norm; the same rate is normal for
many engineering roles. Without a `pay` object no pay check runs.

### Lookalike search

With `--lookup`, `domain_check.py` guesses the real domain a suspect one may be
copying and checks which guesses exist. Guesses: the company's name, the domain
with filler words (`talent`, `hq`, `careers`, `jobs` and similar), hyphens or
look-alike characters (`rn` for `m`) undone under common TLDs, one-letter typos,
and the profile's `known_domains` within edit distance. A guess counts only if
it resolves and is older than the suspect by at least 180 days. The match is a
lead, not proof: confirm that the older site belongs to the company the
posting names, and that the real site never links to the suspect.
