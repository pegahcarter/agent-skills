---
name: after-merge
description: Wrap up a merged pull request with a recap, branch cleanup and a CI check. Use after any PR merge, or when the user says a PR was merged.
---

# After merging a PR

## Delete the merged branch

Delete the outdated branch on the remote and locally, along with any temporary worktree that was made for it.

Immediately before deleting each branch, list the open PRs based on it, because GitHub closes an open PR when its base branch is deleted and one may have been opened since an earlier check.

```bash
gh pr list --base <branch> --state open
gh pr edit <n> --base <target>
```

Retarget each listed PR to the branch the deleted one was merged into, then delete.

## Sync

Check out the branch that was merged into, pull the merged commits, and resolve any CI issues without being asked. Fix them on a new branch with a PR. Never commit the fix to the default branch, unless the project's own instructions say to.

## Recap

Give a real narrative recap, normally 2 to 5 short paragraphs: the original problem, the root cause, what changed and why, and the important architecture or ownership boundary.
