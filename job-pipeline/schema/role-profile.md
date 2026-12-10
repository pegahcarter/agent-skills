# Role profile

`role_profile.json` records what the user is looking for. Role setup
(`prompts/role-setup.md`) writes it. Everything role-specific comes from it:
the title patterns in `scripts/ats_check.py`, the scope and tier text in the
data refresh prompt, and the choice of sources in the user's `catalog.md`.
`profiles/engineering.json` is the default and a worked example.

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

`scripts/scam_check.py` flags likely scams and spam before a role reaches the
sheet. A flag is either known (the company or a domain is on the recorded
list) or scored. One known flag, or `reject_score` scored flags, gives the
verdict `reject`. Any other flag gives `review`. No flags gives `ok`.

| Check | Flags a posting when | Kind |
|---|---|---|
| `known_scam` | the company name, or a domain in its url, sender or text, is in `profiles/known_scams.json` or the profile's `known_companies` and `known_domains` | known |
| `pay_outlier` | stated pay, converted to the `pay.unit`, is above `pay.max * max_factor` or below `pay.min * min_factor` | scored |
| `near_duplicates` | `max_duplicates` or more postings from one employer have near-identical titles | scored |
| `not_on_employer_board` | the agent set `on_employer_board` to `false` after checking | scored |
| `payment_request` | the title or text asks for a fee, equipment purchase, check deposit, bank or ID details, or chat-app-only contact | scored |

`scam_filter` keys, with defaults: `max_factor` 1.5, `min_factor` 0.5,
`max_duplicates` 3, `similarity` 0.85 (titles also match when one contains the
other), `reject_score` 2, `disabled` (check names to turn off),
`known_companies`, `known_domains` and `extra_payment_patterns` (regexes) to add
to the shared lists.

The pay norm depends on the role, so set it from role setup. A $45 an hour
data entry posting is far outside a $15 to $28 norm; the same rate is normal for
many engineering roles. Without a `pay` object no pay check runs.
