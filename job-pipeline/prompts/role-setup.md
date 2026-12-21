# Role setup prompt

Run this once, before the data refresh agent is scheduled, and again whenever
the user changes what they are looking for. It needs no sheet, email or API
keys. It needs web fetch and a shell. Write the results beside the user's
`config.yaml`, never inside the skill folder.

Output: `role_profile.json` (format in `schema/role-profile.md`), a
role-specific `catalog.md`, and the scope fields in `config.yaml`.

---

STEP 1: ASK WHAT THE USER IS LOOKING FOR
Ask these in one message and wait for the answers. Do not guess the role type
from the sheet, the config or an earlier search.

1. What kind of role(s) do you want? Name them in your own words. Several are
   fine.
2. First degree of fit: the roles you most want. What makes a role a first
   choice (the work, and the kind of employer if it matters)?
3. Second degree: roles you would still take and want to see.
4. Third degree: roles you would only take as a fallback, or that you want
   listed but tagged. Say "none" if you want no third tier.
5. Which job titles or words should rule a role out (seniority, functions,
   kinds of employer, pay type, on-site work)?
6. Which locations, time zones and levels are allowed?
7. What does this role normally pay, and per what (hour, month or year)? Give
   a low and a high. Pay far outside this range is treated as a scam signal.
8. When and how often should each agent run? Give a frequency and a local time
   for the email sync (checks your mail and follow-up dates) and for the data
   refresh (finds new openings; the longer and costlier run). If you have no
   preference: both every Monday at 04:37. Scheduled runs use model usage, so
   more frequent runs cost more.

If an answer is vague ("anything remote"), propose a concrete reading and ask
the user to confirm it. A user with one role type still gets three degrees:
for example the exact role, the same work in a neighboring industry, and a
looser related role.

STEP 2: WRITE THE ROLE PROFILE
Write `role_profile.json`. For each tier, write `describe` as a rule another
agent can apply without asking, and list the title words a posting for that
tier is likely to use (include common spellings and hyphen variants). Then
check it:

```bash
python3 scripts/ats_check.py --profile role_profile.json --since 2099-01-01 ashby:nosuchslug
```

must exit with only a `fail` line for the board and no profile error. Test the
patterns on 10 real titles from a live board: some that should match, some that
should not. Fix terms that match too much (a short word inside a longer one) or
too little.

Add `pay` from answer 7 (format in `schema/role-profile.md`). Add `scam_filter`
only to change a default. If the user gave no range, propose one from current
postings for the role, say it is an assumption, and get a yes.

Show the user the tiers, exclusions and pay range in plain language and get a yes before
going on.

STEP 3: FILL THE CONFIG
In `config.yaml`, set from the profile and the answers:

- `scope.target_roles` from `summary` and the tier titles
- `scope.tier_rules` from each tier's `fit`, tier number and `describe`
- `scope.target_levels`, `scope.allowed_locations`, `scope.excluded_regions`
  and `scope.excluded_company_types` from the answers
- `timezone` and `schedules` from answer 8, and `email.lookback_days` as the
  longest gap between email runs in days, plus one
- `sources.mcp_connectors`: the job MCP connectors the user has connected that
  fit these roles (see "Job board MCP connectors" in `sources/catalog.md`), or
  "none"
- `profile` and `catalog`: the paths to the two files from this step

The ATS script needs nothing else: `ats_check.py --profile` uses the same file,
so its title patterns follow the roles.

STEP 4: BUILD THE CATALOG
Build a fresh `catalog.md` for these roles. Do not copy the whole skill
catalog.

1. Read `sources/catalog.md`. Keep a source only if its "Fits" line covers the
   chosen roles. Employer job boards stay for every profile.
2. Search the web for free sources that list these roles and are not in
   `sources/catalog.md`: job boards for the role's field, industry or funder
   boards, and company lists. Free, no login, no bot check. Skip anything that
   needs a paid plan.
3. Run each kept or new source once by hand with the profile's `queries`.
   Record the endpoint, limits, wait between calls, quirks, how many matching
   rows it returned and today's date. Drop a source that returns nothing
   relevant and list it under "Tried and not used" with the reason.
4. Mark each source with its pull-date tab (Shortlist for job sources,
   Companies for company lists, New Raises for funding sources) and a letter,
   so `prompts/data-refresh.md` can refer to it.
5. If the roles have no funding news or no company lists worth reading, leave
   those sections out.

Then rewrite the SOURCES list in the data refresh prompt from the new catalog,
one lettered entry per source, with the profile's `queries` in place of the
engineering ones. Run `scripts/ats_check.py --profile` on three real boards for
the new roles and confirm it prints plausible matches.

STEP 5: REPORT
Send one short message: the roles and three tiers as written, the exclusions,
the time and frequency of each run, the MCP connectors to use,
the sources kept and dropped, where the three files are, and every default you
chose. Say what the user still has to do (fill the sheet id, add keys, create
the scheduled tasks).
