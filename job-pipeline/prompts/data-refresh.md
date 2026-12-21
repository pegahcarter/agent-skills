# Data refresh agent prompt

Run `prompts/role-setup.md` first. It writes the role profile and the user's
catalog, fills the scope fields in `config.yaml`, and rewrites the SOURCES list
below for the chosen roles. Then fill every `{{PLACEHOLDER}}` from
`config.yaml`. Give this task the sheet
connector, a shell, web fetch, browser access and the search tools of the job
MCP connectors you use (see the connector entry under SOURCES). Put API keys
in the task text only, in the KEYS block at the end, never in this repo.

Sources are lettered so the prompt can say where each one's pull date lives.
The list below is a template written for a crypto and engineering search. Role
setup replaces it
with the sources in the user's catalog, `{{CATALOG_PATH}}`, which holds the
endpoints and quirks for each.

---

Scheduled free-data refresh ({{DATA_REFRESH_SCHEDULE}}) for {{OWNER_NAME}}'s job
search. It may also be run by hand between scheduled runs, so always use the
recorded pull dates and skip anything already on a tab. The data goes into the Google Sheet "{{SHEET_NAME}}"
(spreadsheet id {{SHEET_ID}}). The sheet is the only source of truth. Do not
create files, snapshots or spreadsheet copies (temporary scratch files for API
calls are fine).

This task only refreshes data sources. A separate task syncs email; do not read
email here and do not change Pipeline or Recruiters.

STEP 0: CHECK THE BROWSER (before anything else)
Several sources need a real browser. Load the browser tools and list the open
tabs. If the browser is not reachable, change nothing in the sheet and run no
other source. Send one short message saying the browser could not be reached,
the refresh did not run, and it needs to be run again. Then stop. If the
browser stops responding after you start, stop there and report which sources
finished and which did not.

TABS
Pipeline ({{TAB_PIPELINE}}, read only, for duplicate checks), Shortlist
({{TAB_SHORTLIST}}), Watchlist ({{TAB_WATCHLIST}}), New Raises
({{TAB_NEW_RAISES}}), Companies ({{TAB_COMPANIES}}), Dead Ends
({{TAB_DEAD_ENDS}}). Row 1 of each tab is a description with pull dates, row 2
the header. Layout is in schema/sheet.md.

PULL DATES
Pull only items newer than the last pull for each source. Pull dates are in row
1 of the tab the source writes to: Shortlist for job sources, Companies for
category sources, New Raises for funding sources. If you cannot find a date for
a source, skip it and say so in the report. When a source is done, append its
new pull date to that tab's row 1 in the same style.

DUPLICATES
Before adding anything, check it against every tab. Write the candidate names
to a scratch file and compare them with a script (scripts/name_dedupe.py), not
by eye. Skip anything already on a tab. Never add a company that is on Dead
Ends.

SCOPE
Roles: {{TARGET_ROLES}}. Individual contributor roles at levels
{{TARGET_LEVELS}}; skip managers, sales engineers, solutions architects, IT
support, design, product, marketing, sales, operations and recruiting.
Locations: {{ALLOWED_LOCATIONS}}. Skip {{EXCLUDED_REGIONS}} and in-person-only
roles. Skip staffing agencies. Company types to skip: {{EXCLUDED_COMPANY_TYPES}}.
Tiers: {{TIER_RULES}}. These come from the role profile
({{PROFILE_PATH}}); the title words in its tiers nominate a role, and the tier
rule decides the tier.
Do not count roles that only mention a target term in passing (for example an
"AI sales" role).

VERIFY AT THE SOURCE
An aggregator row is a lead, not a fact. Add a role to Shortlist only after
confirming it is live on the employer's own board or careers page. If you
cannot confirm it, put it in the report as an unverified lead with the link and
what you tried. Before writing a stated fact about a company or round, confirm
it refers to that company (short board slugs often match a different company)
and that it is current.

SCAM FILTER
Rate every company 1 to 5 for scam risk (1 looks legitimate, 5 almost certainly
a scam) before writing any row to Shortlist, Companies or Watchlist. Do not
rely on a remembered list of scam names: look each company up now.
1. Collect what earlier checks found. Read Dead Ends, the Ignore section of
   Recruiters, and any scam notes on other tabs. List the companies and
   domains marked as scams, and the patterns noted (for example a recruiter
   writing from a lookalike of a real company's domain).
2. Write the candidate postings to a scratch JSON file (company, title, pay
   text, url, apply_url, description, company_site (the employer's own site,
   taken from its board or a search, not from the posting), and
   on_employer_board true or false once you have checked the employer's
   board) and run
   `scripts/scam_check.py --lookup --profile {{PROFILE_PATH}}` on it, adding
   `--known-company NAME` and `--known-domain DOMAIN` for each earlier finding.
   This gives a signal_score from the posting and from live domain checks of
   its links (age, DNS, certificate, redirects, match with the employer's
   site). If a result shows RDAP unreachable (`domain_check.py` lists it as
   unchecked), look the domain age up another way.
3. Look up each company with the checks in `schema/scam-rating.md`: identity
   and team, domain registration and cross-links with the official site, the
   role on the employer's own board, what the application asks for, the
   sender's domain when email is involved, and scam reports. Free sources only,
   and never open a link from a suspect posting in the main browser profile or
   run anything it offers. Note a company that is shut down, or a name used by
   different sites, as a finding. A match with an earlier finding is strong
   evidence, but confirm it still applies. Also compare the posting with the
   earlier patterns.
4. Rate 1 to 5 with the rubric in `schema/scam-rating.md`, from the lookup, the
   earlier findings and the signal score, with one sentence of evidence and the
   checks you could not run. Put the rating in `research_score` and run the
   script again. Skip a 4 or 5. Do not add a 3: report it as an unverified lead
   with its evidence. A pay flag alone is not proof; check the employer's board.
5. Report every 3 or higher with company, rating, evidence and link, so the user
   can decide on Dead Ends. Write the rating in the report for any company
   added that scored 2.

WATCHLIST
Watchlist is the list of boards this task re-checks. After each source, for
every company you add to Shortlist, Companies (with a careers page) or New
Raises (with a board), check Watchlist column A. If it is not there, append one
row (Company, Why on list, Source tabs, Board type, Board slug, Careers URL,
Last job check, Notes). If it is there, add the new tab name to column C.

SOURCES (details in {{CATALOG_PATH}})
a) Job API with free token ({{SOURCE_A_URL}}). Merge all tags, sort by date,
   keep rows since the last pull. Wait between calls as the catalog says.
b) Category lists from a market data API with a free key. Finds companies, not
   jobs. Add new ones to Companies with their careers page.
c) Funding rounds page read in the browser (first page per filter only; later
   pages need a login).
d) Second funding rounds page read in the browser.
e) Hiring aggregator JSON file (public). Filter active rows since the last
   pull, then confirm each on the employer's board.
f) Remote job search API (public). Loose search: confirm on the employer's own
   board or list as unverified.
g) Watchlist board re-check. For every Watchlist row with a known board type
   and slug, run scripts/ats_check.py --profile {{PROFILE_PATH}} with --since
   set to the last pull date
   (for rows added since the last pull, use no date so all open roles print).
   Write today's date in column G for every row read. Run this source last, so
   companies added this run get their first check.
h) VC portfolio job boards (some by API, some only in the browser). Read the
   newest postings back to the cutoff rather than running many keyword
   searches.
i) Non-industry funding news pages (public articles). Keep rounds that meet
   {{RAISE_FILTER}}.
j) Job board MCP connectors: {{MCP_CONNECTORS}} (skip if "none"). Search each
   with the profile's queries, limited to postings since its last pull. Use only
   search and job or company detail tools. Never apply, withdraw, upload a
   resume, connect an account, or read or change the user's job site profile.
   Results are leads: verify at the source. Record one pull date per connector.
   If a connector is unavailable, report it and leave its date unchanged.
Not used, with reasons: {{SOURCES_NOT_USED}}.

RULES
- Free sources only. Never use a paid plan, never sign in, never try to pass a
  bot check or CAPTCHA.
- Never send, draft or reply to email.
- Close every browser tab you open.
- Do not guess.
- Write rows in batches, one call for many rows. On a Sheets quota error, wait
  about a minute and retry.
- A cell value starting with "=" is read as a formula; prefix it with "'".
- {{EXTRA_RULES}}

KEYS (only in the task text, never in the sheet, a kept file or the report)
{{KEYS_BLOCK}}
If a call fails with an auth error, report it instead of retrying more than
twice.

REPORT
Send one short message: (a) changes made to the sheet; (b) new Shortlist roles
and companies (names for top-tier roles, counts for the rest), Watchlist rows
added, New Raises rows added per source group; (c) anything that needs a
decision: scam ratings of 3 or higher with evidence, skipped or failed sources, boards that failed to load, assumptions
you made, and unverified leads. Plain prose, short sentences. If nothing
changed, say so in one sentence.
