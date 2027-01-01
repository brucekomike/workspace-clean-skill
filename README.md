# workspace-clean-skill

Portable Agent Skill `workspace-clean`: one-shot, read-only inventory of every Git repo under a
workspace, followed by user-approved commits, merges and pushes. The skill is intentionally a
review/approval workflow, not an unattended cleanup tool.

```bash
python3 ~/.agents/skills/workspace-clean/scripts/scan.py <workspace-root>
```

The scanner reports working-tree paths/counts, current branch and upstream, ahead/behind counts,
local branches ahead of a default-branch candidate, worktree holders and masked remote destinations.
It also lists every `AGENTS.md`/`AGENT.md` rule file it finds (paths only): subtree routines the
agent must read and apply before proposing actions. It prints no file contents or commit subjects
and performs no Git writes or network operations.

The agent then asks about exact commit paths/messages, source → target merges and branch → remote/ref
pushes, and may **suggest** a better subfolder (or a new one) for a repo whose nature does not fit
its subfolder's stated purpose — placement is suggestion-only; the skill never moves repos or
creates folders. No action occurs before explicit approval. It never deletes files/branches, stashes,
resets, rewrites history or force-pushes. Merge approval and push approval remain separate; this skill's
one-shot asks are independent of mission-kickoff's `MK_MERGE` and `git-policy`'s `.config/.git-policy.sh` (legacy `.push.sh`).

Requires Python 3 and Git. Layout: `.agents/skills/workspace-clean/{SKILL.md,scripts/scan.py}`.
