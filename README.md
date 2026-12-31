# agent-skills

[![CI](https://github.com/pegahcarter/agent-skills/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/pegahcarter/agent-skills/actions/workflows/ci.yml)

Claude skills built from real projects. Each skill has its own folder. The
larger ones add prompts, schemas, field notes from actual use, and scripts that
use only the Python standard library and come with tests. No folder holds
personal data: you bring your own config, sheets and files.

## Skills

| Skill | What it does |
|---|---|
| [job-pipeline](job-pipeline/) | A role setup for any kind of job search, then two scheduled agents that sync job-search email and refresh job and funding leads into one Google Sheet. |
| [trip-planner](trip-planner/) | Plans a multi-week road trip from one itinerary file, with trackers for hotels, restaurants and producers. |
| [secret-exposure](secret-exposure/) | Finds the secrets a local AI agent could read, in one repo or the whole machine, and helps move each one out of its reach. Lists paths and names, never values. |
| [check-dependents](check-dependents/) | A checklist to run before a commit, for finding everything that depends on the change: callers, docs, tests, specs and cost. |
| [after-merge](after-merge/) | Cleans up after a merged pull request: retargets open PRs, deletes the branch, syncs, fixes CI and recaps the work. Needs the GitHub CLI (`gh`). |
| [forge-attest](https://github.com/crossecute/forge-attest) | Builds Gnosis Safe transactions as Forge scripts and proves the queued transaction is their output. Lives in its own repo. |
| [shotpost](https://github.com/pegahcarter/shotpost) | Turns phone clips into finished short vertical videos and posts them to seven sites. Lives in its own repo, with the command line tool it uses. |

forge-attest is not a folder in this repo. It is a Claude Code plugin with
two skills that run scripts from the plugin's own root, so it installs as a
plugin only. This repo's marketplace points to its default branch. To pin a
reviewed commit, follow its README instead.

shotpost is not a folder in this repo either. Its skill is part of the
[shotpost package](https://github.com/pegahcarter/shotpost#install), so install
the package first. If you use Claude Code, `shotpost setup` then puts the skill
in `~/.claude/skills/` and you don't need the plugin too. The plugin follows
the default branch of the shotpost repo.

## Install

Install only the skills you want. Each one works on its own.

**Claude Code, as plugins.** This repo is a plugin marketplace named
`pegahcarter`. Add it once, then install any of the seven:

```bash
claude plugin marketplace add pegahcarter/agent-skills
```

```bash
claude plugin install trip-planner@pegahcarter
```

The others are `job-pipeline@pegahcarter`, `secret-exposure@pegahcarter`,
`check-dependents@pegahcarter`, `after-merge@pegahcarter`,
`forge-attest@pegahcarter` and `shotpost@pegahcarter`.
Claude Code keeps the installed copy in its plugin cache and replaces it on
update, so keep your `config.yaml` outside it and tell the skill where it is.

**Claude Code, as a folder.** Copy or symlink one skill folder into
`~/.claude/skills/`:

```bash
cp -r trip-planner ~/.claude/skills/trip-planner
```

```bash
ln -s "$PWD/trip-planner" ~/.claude/skills/trip-planner
```

Claude Code picks up the new skill in a running session. If
`~/.claude/skills/` did not exist when the session started, run
`/reload-skills`. If the skill folder has a `config.example.yaml`, copy it to
`config.yaml` there and fill it in.

**Claude app.** Code execution must be enabled (on individual plans, under
Settings > Capabilities; on Team and Enterprise, an owner enables it). Zip one
skill folder so the folder itself is at the root of the zip:

```bash
zip -r trip-planner.zip trip-planner
```

Then go to Customize > Skills, click "+", choose "Create skill", then
"Upload a skill", and select the zip.

## Scheduled tasks

job-pipeline also runs as two scheduled tasks, one per agent. Setup steps are
in [job-pipeline/README.md](job-pipeline/README.md#setup).

## Tests

Run all three offline test suites from the repo root. No extra packages, API keys
or personal config are needed:

```bash
python3 -m unittest discover -s job-pipeline/tests -v
python3 -m unittest discover -s secret-exposure/tests -v
python3 -m unittest discover -s trip-planner/tests -v
```

[CI](.github/workflows/ci.yml) runs each skill's tests separately on Python
3.11 and 3.14 for every push and pull request. It can also be run manually
from GitHub Actions.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for change guidelines, validation
commands and pull request rules.

## License

MIT. See [LICENSE](LICENSE). Each skill folder carries its own copy, so the
notice stays with a skill that is installed or copied alone.
