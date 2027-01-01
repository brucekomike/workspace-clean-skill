---
name: workspace-clean
description: One-shot review of every git repository in a workspace: inspect working-tree changes, feature branches and local commits not pushed, then ask the user what to commit, merge and push. Use when asked to clean up, tidy, sync, review or "clean the workspace". This is a guided workflow, not a cleanup daemon, and never deletes files.
compatibility: Requires Python 3 and git. Read-only scan; git changes and network pushes happen only after the user approves specific repositories, paths, branches, remotes and refs.
---

# One-shot workspace cleanup

Do one pass over the named workspace. **Inventory first, ask second, act only on the user's
choices, then rescan and report.** Do not run this as a background/periodic task.

Resolve `<skill-dir>` from the path this `SKILL.md` was loaded from; do not assume the
current working directory.

## 1. Identify the root; do not guess

Use the root the user named. If they did not name one, inspect the current path for an existing
workspace marker (for example `.config/.mission-kickoff.sh` or `.config/.git-policy.sh`, legacy `.push.sh`). If none
identifies exactly one root, ask which workspace to review. Never silently treat `$HOME` as the
workspace.

## 2. Read-only inventory

```bash
python3 <skill-dir>/scripts/scan.py <workspace-root>
```

This only reads Git metadata. It reports every discovered repo, changed path names and counts,
branch/upstream ahead/behind counts, local branches with commits not in the likely default branch,
worktree locations, and remotes. Remote credentials are masked/flagged; commit subjects and file
contents are never printed. It does **not** stage, commit, merge, push or delete anything.
It skips common generated/cache directories and does not follow symlink directories; the scan
reports those counts so you can inspect them separately if they may contain repositories.
A directory containing a **`.noscan`** dot-file is excluded subtree-wide (including a repo in
the flagged directory itself); these skips are counted and named in a NOTE like every other
exclusion. All three workspace scanners (mission-kickoff, workspace-clean, workspace-qa)
honor the same flag.

For centralized per-repo exclusions (without adding untracked dotfiles inside cloned repos),
create `<workspace-root>/.config/.workspace-clean.conf`:
- `skip-repo <pattern>` (or bare `<pattern>`): skip the matching repo completely (counted and named in a NOTE).
- `skip-branch-review <pattern>`: still inspect working tree and upstream status, but skip branch-merge review (useful for repos using branches for release series/versions).
Patterns match the repo path relative to `<workspace-root>` (exact path, directory prefix, or `fnmatch` glob).

If it reports a repo error, depth limit, missing default branch or uncertain remote, surface that
uncertainty; don't fill gaps by guessing. If there are many repos, group findings and ask about
specific ones, not "clean everything?".

**Read the subtree rule files.** The scan lists every `AGENTS.md`/`AGENT.md` it finds (paths
only). Workspace routines are documented in these subfolder rule files — what belongs in a
subtree, config-vs-code rules, retired/don't-touch trees, scanner exclusions that are by design.
Read each one that covers a repo you are about to summarize, and let it constrain the findings
and proposals: a subtree marked retired gets no commit/merge/push proposals unless the owner
explicitly asks; a "config, not code" rule turns tracked site config into a finding; a by-design
scanner exclusion is not a coverage gap. Rule files constrain proposals — they **never grant
approval**; every operation still needs the user's explicit per-operation choice.

## 3. Present choices and wait

Summarize by repo, then ask the user to choose each action separately:

1. **Commit:** list staged, modified and untracked paths separately. Ask which exact paths to
   include, and the commit message. Untracked files are not included unless selected explicitly.
2. **Merge:** show each local branch with commits not in its base, the proposed target branch,
   commit count and whether it is checked out in another worktree. Ask which exact source → target
   pairs to merge. Never merge a branch still in an active agent worktree.
3. **Push:** show branch, number/hash of commits ahead, configured upstream/remote and whether
   the remote URL is credential-free. Mark branches checked out in another worktree as active;
   don't offer them for push until the owner confirms the worker is finished and the worktree is
   clean. Ask which exact branches and target refs to push.
4. **Placement (suggest only):** where a subfolder's rule file or the workspace's category
   convention states a purpose, check each repo under it against that purpose. If a repo is not
   covered — a personal project inside a work-fleet subtree, a vendored clone among owned tools —
   report the mismatch and **suggest** a better existing subfolder, or a new one with a proposed
   name and purpose. Never move a repo or create the subfolder in this run: relocation breaks
   worktree pins, symlinks, cron paths and scanner assumptions, so it is a separate task the
   owner approves and executes with those checks. No answer means no suggestion acted on.

A single explicit answer can approve several named operations, but the plan must state each repo,
path set, merge direction, or push destination before proceeding. **Do not treat the workspace
push signal, `MK_MERGE=auto`, a previous yes, or a worker's claim as approval for this run.** This
one-shot skill always asks; it is deliberately separate from both settings.

If the user declines or defers an item, leave it untouched. No answer means no action.

## 4. Execute approved work in order

### Commits

- Recheck `git status` immediately before staging. Stage only the exact paths the user selected;
  never use `git add -A` or `git commit -a`.
- Inspect staged diff (never echo suspected secret values). If `repo-sanitize` is installed,
  run its scanner before committing. A secret finding means stop, report by file/rule/fingerprint,
  and ask how to remediate; do not commit it.
- Commit only with the approved message and only in the approved repo. If the index changed since
  approval, stop and ask again.

### Merges

- Before each merge, recheck both refs exist, the target worktree is clean, and the source branch
  is not checked out in another worktree or reported as active. Confirm the target branch is the
  one approved.
- Run a normal `git merge --no-ff <source>` in the target checkout only after approval. If there
  is a conflict, abort the merge, leave the repo clean and ask the user; never resolve conflicts
  automatically in this cleanup run.
- Do not delete source branches. Merging does not imply permission to push.

### Pushes

- Rescan after commits and merges, then ask again if the actual commit set or remote differs from
  the approved plan. Verify the configured remote and exact target ref immediately before pushing.
- If the branch is checked out in another worktree, stop until the owner confirms that worker is
  finished; verify that worktree is clean before pushing.
- Stop if a remote URL embeds credentials or points somewhere unexpected. Do not substitute a
  guessed remote, use a proxy-rewritten URL without verification, or push a branch with no approved
  destination.
- Use only a plain `git push <remote> <local-branch>:<approved-ref>`. Never force-push, delete
  remote refs, push tags, or push other branches as a side effect. A rejected/non-fast-forward
  push is a stop; do not retry with force.
- When `PUSH_MODE="ask"` (or the user defers pushes for later approval), you may export unpushed
  repos (`ahead > 0`) to `<workspace-root>/.local/pendings/<slug>.json`:
  ```bash
  python3 <skill-dir>/scripts/scan.py <workspace-root> --export-pendings --reason "PUSH_MODE=ask"
  ```
  Tools like `kore` (`P` key) read `.local/pendings/*.json` so the user can inspect and approve
  pushes interactively without re-typing in the agent IDE.

## 5. Finish

Run the scanner again. Report what committed, what merged, what pushed, what remains, and any
errors. Say clearly that no declined/deferred work was changed. Do not claim "clean" if any repo
was inaccessible, depth-limited, or still dirty/ahead.

## Boundaries

- This skill does not delete files, stash changes, reset/clean a tree, rewrite history, or remove
  branches. It does not move repositories or create subfolders — placement findings are
  suggestions for a separately approved task.
- It does not override `MERGE_MODE` / `MK_MERGE` or `.config/.git-policy.sh` (legacy `.push.sh`); it always
  asks about this run's chosen actions and never couples merge approval to push approval.
- A clean working tree is not the same as a clean workspace: include untracked files, local
  branches and unpushed commits in the inventory.
