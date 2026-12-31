---
name: secret-exposure
description: Finds the secrets a local AI agent could read (API keys, private keys, .env files, saved logins, tokens in shell history) in one repo or across the whole machine, then helps move each one out of the agent's reach. Use when the user asks what Claude, Codex or another agent can see or leak, whether .env files or environment variables are safe from agents, how to get secrets off a machine or into 1Password or another secret manager, or wants a codebase or computer audited for exposed credentials. Lists paths and variable names, never values.
---

# Secret exposure

An agent that can run commands can read any file its user can read. `.gitignore` only keeps a file out of git. A deny rule blocks the commands someone thought to list, and there is always another way to write one. So a secret is safe from an agent only when the agent's commands can't reach it.

Three steps: scan, sort, then move one secret at a time.

## Never handle a value

Whatever you read goes to the model provider and into a transcript on disk, which is one more copy of the secret. So through every step:

- Use the scanner's paths and names. Don't open the files it lists, even to check a finding. Ask the user what a file is.
- Don't print, copy, encode or move a value, and don't pass one to a tool. This includes 1Password's `append_secrets`. The user enters values in the secret manager's own app.
- If you see a value anyway, say so and treat that secret as exposed.
- A `Read` deny rule is the user's decision. The scanner skips those paths, so don't look at them another way.

## 1. Scan

```bash
python3 scripts/scan.py repo PATH
python3 scripts/scan.py machine
```

Run it from this skill's folder. `machine` covers the home folder and shared folders such as `/etc` and `/tmp`, and can take a minute or more, so run it in the background. Scan one project first when the user is unsure.

The output has up to six parts: names the code reads, files that look like secrets, assignments in shell and MCP files, text shaped like a real key, places it did not open, and large text files it did not check.

Report what matters first:

1. Keys in plain text, above all any that control money or production.
2. Secrets committed to git. Deleting the file leaves them in the history, on the remote and in every clone.
3. Saved logins the user still relies on.
4. Encrypted files. They are as safe as their passphrase.

Say what the scan could not tell. It matches names and shapes, so some findings are test data, and a password in an ordinary file is missed. A variable that code reads is not proof that a value exists on this machine.

## 2. Sort

Ask the user what each finding is for. Then give each one a destination:

| The secret | Where it goes |
|---|---|
| Is no longer used | Revoke it at its provider, then delete it |
| Controls funds or signs for production | A hardware wallet or a key service that signs without releasing the key |
| Is used by an app or script | A secret manager, with the app run outside the agent's reach |
| Is an API key the agent's own work needs | A proxy outside the agent's sandbox that adds the key to each request, or a separate key with narrow permissions, a spending limit and an expiry |
| Has to stay on this machine, such as the agent's own login | Hidden from the agent's commands |

Moving a secret to the cloud is not enough by itself. Each of these leaves it readable by an agent running as the same user:

- **A mounted `.env`.** [1Password's docs](https://www.1password.dev/environments/local-env-file) say every process can read it once it is unlocked.
- **A secret manager's command line tool**, if the agent can run it while it is signed in. Hiding values in its output does not stop a command from using them.
- **A running app's environment.** On Linux, another process of the same user can read it from `/proc`, unless the agent has its own process namespace.
- **A service account token saved on disk.** It opens everything the account can read.

So pair the move with separation: the agent runs in a container, a VM, a cloud session or a sandbox that hides the secret, and the app that needs the secret runs outside it, started by the user. Mocks, a local test chain or test credentials are often all the agent needs.

## 3. Move

Start with the secret that would do the most damage. Finish and check one before starting the next. Use the secret manager the user already trusts. These steps use 1Password.

1. **Agree on the plan.** Name the secret, its destination, what uses it and what will change.
2. **Create a new value where possible.** The old one may already be in transcripts, backups or git history, so moving it unchanged keeps that risk. The user creates it at the provider and puts it straight into the secret manager. A wallet key can't be replaced: that means a new wallet, and the user moves the funds.
3. **Store it.** The user adds it to a [1Password Environment](https://www.1password.dev/environments) in the app. You can create the Environment and check its variable names, because 1Password's [agent server](https://www.1password.dev/environments/mcp-server) does not return values.
4. **Change how the app gets it.** The user runs the app from their own terminal, such as `op run --environment ID -- COMMAND`. Commit a template with variable names only.
5. **Hide what stays.** Limit what the agent's commands can open. In Claude Code, turn on the sandbox, list files and variables under [`sandbox.credentials`](https://code.claude.com/docs/en/sandbox-setup#protect-credentials), and turn off unsandboxed retries. The sandbox covers shell commands only, so add a `Read` deny rule for the same path. Security settings are the user's to change: show the exact edit and wait for a yes.
6. **Check the app works** with the new source before anything is removed.
7. **Revoke the old value, then delete the local copy.** Get a yes for each file, naming its path and saying it can't be undone. Revoking matters more, since deleting does not reach backups, history or transcripts. If a value was committed, revoke it even if the repository is private.

## 4. Check

Run the scan again. Then, from the agent's own shell, confirm that it can't reach what moved, without reading it: `test -r PATH && echo readable || echo blocked`. For a variable, check its exact name the same way. A mounted `.env` that still says `readable` is open to the agent whenever 1Password is unlocked.

If a check that should say `blocked` says `readable`, the move is not finished. Tell the user which secrets are out of reach, which are still readable, and which old values still need revoking.
