# workspace-clean-skill

One-shot Agent Skill `workspace-clean`, packaged in `.agents/skills/workspace-clean/`.

## Invariants

- `scan.py` is strictly read-only. No `git add/commit/merge/push`, no destructive Git commands,
  no network operations. Do not print file contents, commit subjects or raw credentialed URLs.
- **Approval is per operation.** Exact repo + paths/message for commits, source→target for merges,
  branch→remote/ref for pushes. Never infer approval from `.git-policy.sh` (legacy `.push.sh`), `MK_MERGE`, prior tasks or a
  worker's claim.
- Never delete, stash, reset, clean, force-push, delete refs or rewrite history.
- Do not merge a branch checked out in another worktree. Do not push an unexpected or
  credential-bearing remote URL. Re-scan before pushes after any commit/merge.
- The scanner must not invent a workspace root. Report errors, depth limits, skipped generated
  directories and un-followed symlinks; don't call an incomplete inventory clean.
- Subtree rule files (`AGENTS.md`/`AGENT.md`) are read-only inputs: the scanner lists their paths,
  the agent reads and applies them to constrain proposals. They never grant approval, and the
  scanner never prints their contents.
- Placement is suggest-only: a repo that does not fit its subfolder's purpose gets a suggested
  subfolder (existing or new), never a move or a mkdir in this run.

## Validation

`python3 -m py_compile .agents/skills/workspace-clean/scripts/scan.py`, then use a disposable
workspace containing: two repos, dirty/staged/untracked paths, one upstream-ahead branch, one
feature branch ahead of `main`, a worktree, a no-remote repo, a credential-like URL (ensure
masked), an `AGENTS.md` in a subfolder (ensure its path is listed and its contents are not
printed), and a directory with a `.noscan` flag containing a repo (ensure the repo is excluded
and the skip is named). Verify the scan does not change any repo's `git status` or `HEAD`.
