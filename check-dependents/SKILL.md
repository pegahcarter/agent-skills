---
name: check-dependents
description: Checklist for finding everything that depends on a change. Use before committing a change to behavior, a signature, a data format, a check, a name or a stated fact, and when correcting a wrong statement in a project.
---

# Check everything that depends on a change

A change is finished when everything that depends on it still holds. Before committing, name what the change alters (a value's role, a check, a signature, a data format, a stated fact) and find each kind of dependent.

- **What reads or derives from it.** If a value now feeds an identity, an authorization, or anything that cannot be changed later, list every other value that must agree with it and every place each is set. Add a check or a test for a mismatch.
- **What calls it.** If shared code now rejects or accepts something new, trace every caller. Where two operations must agree (an action and its preview, a write and its validation), test both with the new input, and compute the value they share in one place.
- **What constrains it.** Re-read the plans, specs and recorded decisions that cover the code. Apply them in the same change, or record why not.
- **What states or names it.** Search the whole repo for the old claim's wording and for each changed name or signature: docs, READMEs, comments and docstrings in source and tests, scripts, config files, provenance headers of vendored code, and the tracking PR's description. A stale claim may only be implied, so also reread every doc that describes what changed. Open every hit and confirm it still says what the citation claims, since a reference that resolves is not enough. If the cited item was deleted, point the citation at where the fact now lives or drop it. Fix a citation that was already wrong before your change too.
- **What tests it.** Fixtures must satisfy the same invariants as production, or say why not. A fixture that could never occur in production can hide the bug a change introduces.
- **What pays for it.** A change to a data format or protocol states its size or cost change, and a variable-size field needs a reason.

Then run the project's linter on the changed files and clear unused-import warnings, which appear when an import's only user moves elsewhere.
