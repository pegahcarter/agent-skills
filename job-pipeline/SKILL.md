---
name: job-pipeline
description: Use when the user wants to set up, run or fix the job-search agents that sync email and refresh job and funding data into a Google Sheet.
---

# Job pipeline

A role setup step and two agents keep a job search current in one Google Sheet. The work lives in
the user's sheet. Your job is to set up or run the agents, keep the sheet
correct, and say what still needs the user.

Paths to `prompts/`, `schema/`, `sources/` and `scripts/` are relative to this
skill's folder (`${CLAUDE_SKILL_DIR}` in Claude Code). `config.yaml` is the
user's copy of `config.example.yaml`. It sits in this folder for a folder
install. For a plugin install it is wherever the user keeps it; ask if you
cannot find it.

## Role setup, then the two agents

- **Role setup** runs first, and again when the search changes. It asks what
  role(s) the user wants, with first, second and third degree of fit, and
  writes a role profile. The profile sets the ATS script's title patterns and
  the data agent's scope and tier rules, and it drives a fresh catalog of
  sources chosen for those roles.
- **Email sync** reads and searches the user's mail, then updates Pipeline,
  Recruiters and the applied or rejected status on Shortlist. It sets a
  follow-up date for every active process. It has read and search mail tools
  only.
- **Data refresh** pulls new openings and funding rounds from free public
  sources, confirms each role on the employer's own board, and adds what fits
  to Shortlist, Watchlist, New Raises and Companies. It never reads email.

Both agents report in one short message: what changed, what is due, what needs a
decision. The sheet layout is in `schema/sheet.md`.

## MCP connectors

| Used by | Connectors |
|---|---|
| Email sync | Gmail (search and read tools only), Google Sheets |
| Data refresh | Google Sheets, and any of the job connectors: Indeed, Dice, ZipRecruiter, Jobs by Workable, Snagajob |

The job connectors are optional. Allowed tools and quirks for each are under
"Job board MCP connectors" in `sources/catalog.md`. Check which ones the user
has connected before naming them in a task.

## Rules

1. The sheet is the only record. Read it before writing, match rows by
   company name, and keep no copies or snapshots.
2. Each agent gets only the tools it needs. The email agent cannot send,
   draft, label or delete mail. The data agent does not touch email.
3. If the browser or another dependency is down, change nothing and report
   that the run did not happen, or which sources finished.
4. Row 1 of each tab records the sources and last pull dates. Pull only newer
   items and append the new date, so a run can be repeated safely.
5. A listing on an aggregator is a lead. Add a role only after it is confirmed
   on the employer's own board. Report the rest as unverified.
6. Deduplicate across every tab with `scripts/name_dedupe.py`, not by eye.
7. Use free sources only. No paid plans, no sign-ins, no bot checks or
   CAPTCHAs.
8. Write rows in batches. On a quota error, wait about a minute and retry.
9. Rate every candidate company 1 to 5 for scam risk before it is added:
   `scripts/scam_check.py --lookup` scores the posting and checks its domains
   (age, DNS, certificate, links), then look the company up on the web and rate
   it with `schema/scam-rating.md`. Skip a 4 or 5, report a 3 as an unverified
   lead with its evidence. The pay range and settings come from the role
   profile.
10. List every default you chose in the report.

## Tasks

| Request | Use |
|---|---|
| Set up for a new kind of search, or change the roles | `prompts/role-setup.md`, then `schema/role-profile.md` for the file format |
| Set up the scheduled tasks | `prompts/email-sync.md` and `prompts/data-refresh.md`, one task each, following Setup in `README.md` |
| Run the email sync now | `prompts/email-sync.md` |
| Run the data refresh now | `prompts/data-refresh.md` |
| Add a source | `sources/catalog.md` for the entry (with a "Fits" line), then the user's own catalog and the SOURCES list in `prompts/data-refresh.md` |

Do role setup before setting up the data refresh task. There is no default role. Ask the user what roles they want, even if the
config already holds a scope.

When setting up the scheduled tasks, fill every `{{PLACEHOLDER}}` in the
prompt from `config.yaml`. Set each task's time and frequency from `schedules`;
if the user has not said what they want, ask. A scheduled task does not run from this folder, so
write script and file paths in the task text as absolute paths into this
folder. Put API keys only in the task text, in the KEYS block. Never write a
key to a file, the sheet, a report or the repo.

When adding a source, record its endpoint, limits and quirks in
`sources/catalog.md`, say which tab holds its pull date, and run it once by
hand before it goes into a scheduled task.
