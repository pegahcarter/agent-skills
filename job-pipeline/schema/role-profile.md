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
  "queries": ["search phrases for aggregator APIs"]
}
```

| Field | Meaning |
|---|---|
| `tiers[].describe` | The rule for the tier, in words, including the employer type if it matters. Becomes `{{TIER_RULES}}`. |
| `tiers[].titles` | Title words that mark a role as a candidate for the tier. `ats_check.py` keeps a title that contains any term from any tier. |
| `exclude_titles` | Title words that drop a role, such as seniority or functions the user does not want. |
| `queries` | Phrases for aggregator search APIs and category lists. |

Rules for title terms:

- Match is case-insensitive and by substring. Spaces and hyphens in a term
  match each other or nothing, so `full-stack` matches "Full Stack" and
  "Fullstack".
- A term of one or two letters (`ai`, `ml`) matches whole words only.
- Tier 1 is the closest fit. A title term only nominates a role. The tier
  itself comes from `describe`, which may depend on the employer, so the agent
  reads the description and the company before assigning it.
- Every tier needs at least one title term. Exclusions are optional.
