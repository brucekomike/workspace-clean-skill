#!/usr/bin/env python3
"""Read-only inventory of git repositories in one workspace. Never changes repositories."""
import argparse
from fnmatch import fnmatch
import os
import re
import subprocess
import sys
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", ".tox", ".nox", "target", "build", "dist", ".next", ".cache", "Pods"}
CRED_URL = re.compile(r"(?i)(://)[^/@]+@")

def git(repo, *args, timeout=15):
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, b"", str(e).encode()

def text(b):
    return b.decode("utf-8", "replace").strip()

def run(repo, *args, timeout=15):
    rc, out, _ = git(repo, *args, timeout=timeout)
    return text(out) if rc == 0 else ""

def discover(root, max_depth, include_hidden=False):
    found = []
    rule_files = []
    noscan = []
    truncated = 0
    skipped_generated = 0
    skipped_symlinks = 0
    skipped_hidden = 0
    hidden_names = set()
    root_depth = len(root.parts)
    for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
        here = Path(current)
        depth = len(here.parts) - root_depth
        # .noscan flag: a directory carrying this dot-file is excluded subtree-wide.
        # Counted and named like every other skip — never silent.
        if (here / ".noscan").exists():
            try:
                noscan.append(str(here.relative_to(root)) or ".")
            except ValueError:
                noscan.append(str(here))
            dirs[:] = []
            continue
        # Subtree/repo routine files: list their paths only, never their contents.
        for rf in ("AGENTS.md", "AGENT.md"):
            if rf in files:
                try:
                    rule_files.append(str((here / rf).relative_to(root)))
                except ValueError:
                    pass
        # Detect before pruning .git: a normal checkout stores it as a directory,
        # while linked worktrees store it as a file.
        has_git = ".git" in dirs or ".git" in files
        if has_git:
            rc, out, _ = git(here, "rev-parse", "--is-bare-repository")
            if rc == 0 and text(out) == "false":
                found.append(here)
            if ".git" in dirs:
                dirs.remove(".git")
        # Bare repos are not working checkouts and have no .git marker; prune their
        # object trees when their standard top-level shape is recognized.
        elif all((here / n).exists() for n in ("HEAD", "objects", "refs", "config")):
            rc, out, _ = git(here, "rev-parse", "--is-bare-repository")
            if rc == 0 and text(out) == "true":
                dirs[:] = []
                continue
        keep = []
        for d in dirs:
            if d in SKIP_DIRS:
                skipped_generated += 1
            elif (here / d).is_symlink():
                skipped_symlinks += 1
            elif d.startswith(".") and not include_hidden:
                # A dot-directory is tool/editor state or a private tree (on the hub that
                # is .config, .storage, .qwen, .nodes) - never a project. Counted and named
                # instead of pruned silently, because an inventory that drops repos without
                # saying so turns "nothing unpushed" into a false claim.
                skipped_hidden += 1
                try:
                    hidden_names.add(str((here / d).relative_to(root)))
                except ValueError:
                    hidden_names.add(d)
            else:
                keep.append(d)
        dirs[:] = keep
        if depth >= max_depth:
            truncated += len(dirs)
            dirs[:] = []
    return (sorted(set(found), key=lambda p: str(p).casefold()), truncated, skipped_generated,
            skipped_symlinks, skipped_hidden, sorted(hidden_names), sorted(rule_files), sorted(noscan))

def parse_status(repo):
    rc, out, err = git(repo, "status", "--porcelain=v2", "--branch", "--untracked-files=normal", "-z")
    if rc:
        return {"error": text(err) or "git status failed"}
    records = out.decode("utf-8", "replace").split("\0")
    result = {"branch": "(unborn)", "upstream": "", "ahead": 0, "behind": 0,
              "staged": 0, "unstaged": 0, "untracked": 0, "conflicts": 0,
              "paths": [], "detached": False, "operations": []}
    for rec in records:
        if not rec:
            continue
        if rec.startswith("# branch.head "):
            result["branch"] = rec[len("# branch.head "):]
            result["detached"] = result["branch"] == "(detached)"
        elif rec.startswith("# branch.upstream "):
            result["upstream"] = rec[len("# branch.upstream "):]
        elif rec.startswith("# branch.ab "):
            m = re.search(r"\+(\d+) -(\d+)", rec)
            if m:
                result["ahead"], result["behind"] = int(m.group(1)), int(m.group(2))
        elif rec.startswith("? "):
            result["untracked"] += 1
            result["paths"].append(rec[2:])
        elif rec.startswith("1 ") or rec.startswith("2 ") or rec.startswith("u "):
            kind = rec[0]
            fields = rec.split(" ", 9 if kind == "2" else 8)
            xy = fields[1] if len(fields) > 1 else ".."
            path = fields[-1]
            if kind == "2":
                # With -z a rename/copy's original path is the next NUL record.
                path = path.split("\t", 1)[0]
            if kind == "u" or "U" in xy:
                result["conflicts"] += 1
            else:
                if xy[0] != ".": result["staged"] += 1
                if xy[1] != ".": result["unstaged"] += 1
            result["paths"].append(path)
    for marker in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer", "BISECT_LOG"):
        rc, p, _ = git(repo, "rev-parse", "--git-path", marker)
        if rc == 0:
            path = Path(text(p))
            if not path.is_absolute(): path = repo / path
            if path.exists(): result["operations"].append(marker)
    return result

def worktrees(repo):
    rc, out, _ = git(repo, "worktree", "list", "--porcelain")
    outmap = {}
    if rc:
        return outmap
    path = ""
    for line in text(out).splitlines():
        if line.startswith("worktree "):
            path = line[9:]
        elif line.startswith("branch refs/heads/"):
            outmap[line[len("branch refs/heads/"):]] = path
    return outmap

def default_branch(repo, branch_names):
    ref = run(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if ref.startswith("refs/remotes/"):
        return ref[len("refs/remotes/"):]
    for candidate in ("main", "master"):
        if candidate in branch_names:
            return candidate
    return ""

def branch_candidates(repo, base, current, worktree_map):
    if not base:
        return []
    names = run(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()
    items = []
    for name in names:
        if name == base:
            continue
        rc, count, _ = git(repo, "rev-list", "--count", f"{base}..{name}")
        if rc or int(text(count) or "0") == 0:
            continue
        active = worktree_map.get(name, "")
        merged = git(repo, "merge-base", "--is-ancestor", name, base)[0] == 0
        items.append((name, int(text(count) or "0"), "already-contained" if merged else "candidate",
                      active, name == current))
    return items

def safe_remote(repo, name):
    url = run(repo, "remote", "get-url", name)
    if not url:
        return "(URL unavailable)"
    if CRED_URL.search(url):
        return "(credentials in URL — hidden; do not push until fixed)"
    # only display host + path for URL remotes; local paths stay as paths
    m = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://([^/]+)(/.*)?$", url)
    if m:
        safe_path = (m.group(2) or "").split("?", 1)[0].split("#", 1)[0]
        return m.group(1) + safe_path
    return url

def load_skip_config(root):
    """Read optional <root>/.config/.workspace-clean.conf without executing anything."""
    cfg = root / ".config" / ".workspace-clean.conf"
    skip_repos, skip_branch_review = [], []
    if not cfg.is_file():
        return skip_repos, skip_branch_review
    for raw in cfg.read_text("utf-8", "replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0] in ("skip-repo", "skip"):
            skip_repos.append(parts[1].strip())
        elif len(parts) == 2 and parts[0] == "skip-branch-review":
            skip_branch_review.append(parts[1].strip())
        else:
            skip_repos.append(line)
    return skip_repos, skip_branch_review

def matches_pattern(rel, patterns):
    for pat in patterns:
        p = pat.rstrip("/")
        if fnmatch(rel, p) or rel == p or rel.startswith(p + "/"):
            return True
    return False

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", help="workspace root; pass explicitly, do not guess")
    ap.add_argument("--max-depth", type=int, default=10, help="maximum directory depth below root (default 10)")
    ap.add_argument("--include-hidden", action="store_true",
                    help="descend into dot-directories too (default: skip them)")
    ap.add_argument("--max-paths", type=int, default=12, help="maximum changed paths shown per repo")
    a = ap.parse_args()
    root = Path(a.root).expanduser().resolve()
    if not root.is_dir():
        print(f"scan: no such workspace directory: {root}", file=sys.stderr); return 2
    repos, truncated, skipped_generated, skipped_symlinks, skipped_hidden, hidden_names, rule_files, noscan = discover(
        root, max(1, a.max_depth), include_hidden=getattr(a, "include_hidden", False))
    skip_repos, skip_branch_review = load_skip_config(root)
    skipped_by_config = []
    if skip_repos:
        kept = []
        for repo in repos:
            rel = str(repo.relative_to(root)) or "."
            if matches_pattern(rel, skip_repos):
                skipped_by_config.append(rel)
            else:
                kept.append(repo)
        repos = kept
    print(f"WORKSPACE CLEANUP — read-only inventory\nroot: {root}\nrepositories found: {len(repos)}")
    if truncated:
        print(f"WARNING: max depth {a.max_depth} reached with {truncated} deeper director(y/ies) not scanned; rerun with a larger --max-depth")
    if skipped_generated:
        print(f"NOTE: {skipped_generated} common generated/cache director(y/ies) were skipped")
    if skipped_hidden:
        shown = ", ".join(hidden_names[:6]) + (" ..." if len(hidden_names) > 6 else "")
        print(f"NOTE: {skipped_hidden} hidden (dot) director(y/ies) were skipped: {shown}")
        print("      repos inside them are NOT in this inventory; rerun with --include-hidden")
    if skipped_symlinks:
        print(f"NOTE: {skipped_symlinks} symlink director(y/ies) were not followed; inspect separately if they may contain repos")
    if rule_files:
        print(f"NOTE: {len(rule_files)} rule file(s) (AGENTS.md/AGENT.md) found — read them before proposing actions:")
        for rf in rule_files:
            print(f"      {rf}")
    if noscan:
        print(f"NOTE: {len(noscan)} director(y/ies) excluded by a .noscan flag: {', '.join(noscan[:8])}"
              + (" ..." if len(noscan) > 8 else ""))
    if skipped_by_config:
        print(f"NOTE: {len(skipped_by_config)} repo(s) skipped by .config/.workspace-clean.conf: {', '.join(skipped_by_config[:8])}"
              + (" ..." if len(skipped_by_config) > 8 else ""))
    if not repos:
        print("No git repositories found. Check the root or increase --max-depth."); return 0
    errors = 0
    seen_common_dirs = set()
    for repo in repos:
        rel = str(repo.relative_to(root)) or "."
        status = parse_status(repo)
        print(f"\n[{rel}]")
        if "error" in status:
            print(f"  ERROR: {status['error']}"); errors += 1; continue
        branch = status["branch"]
        print(f"  branch: {branch}{' (detached)' if status['detached'] else ''}")
        print(f"  working tree: staged={status['staged']} unstaged={status['unstaged']} untracked={status['untracked']} conflicts={status['conflicts']}")
        if status["operations"]:
            print("  git operation in progress: " + ", ".join(status["operations"]) + " — do not commit/merge/push here")
        if status["upstream"]:
            print(f"  upstream: {status['upstream']} | ahead={status['ahead']} behind={status['behind']}")
        elif branch not in ("(unborn)", "(detached)"):
            print("  upstream: none (not published/tracking)" + (f" | local commits={status['ahead']}" if status['ahead'] else ""))
        for path in status["paths"][:a.max_paths]:
            # repr protects terminal control characters and newlines in filenames.
            print(f"    changed: {path!r}")
        if len(status["paths"]) > a.max_paths:
            print(f"    ... {len(status['paths']) - a.max_paths} more path(s)")
        remotes = run(repo, "remote").splitlines()
        for remote in remotes:
            print(f"  remote: {remote} -> {safe_remote(repo, remote)}")
        wt = worktrees(repo)
        common = run(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
        common = str(Path(common).resolve()) if common else str(repo)
        if common in seen_common_dirs:
            print("  branch review: shared Git repo; branch list shown at its primary checkout")
        else:
            seen_common_dirs.add(common)
            base = default_branch(repo, run(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines())
            if matches_pattern(rel, skip_branch_review):
                print("  branch review: skipped (.config/.workspace-clean.conf)")
            elif base:
                print(f"  merge base candidate: {base}")
                for name, count, state, active, is_current in branch_candidates(repo, base, branch, wt):
                    note = f"checked out at {active}" if active else ("current checkout" if is_current else "not checked out")
                    print(f"  branch review: {name} has {count} commit(s) not in {base}; {state}; {note}")
            else:
                print("  merge review: no main/master or origin/HEAD found; choose a base explicitly")
        # List commits to push without exposing commit subjects.
        compare_ref = status["upstream"]
        compare_label = compare_ref
        if not compare_ref and base and branch not in ("(unborn)", "(detached)") and branch != base:
            compare_ref = base
            compare_label = f"{base} (no upstream; these commits are not in the base)"
        if compare_ref and (status["ahead"] or not status["upstream"]):
            rc, hashes, _ = git(repo, "rev-list", "--reverse", "--max-count=20", f"{compare_ref}..HEAD")
            _, total, _ = git(repo, "rev-list", "--count", f"{compare_ref}..HEAD")
            count = int(text(total) or "0")
            if rc == 0 and count:
                shown = ", ".join(text(hashes).splitlines())
                suffix = f" … ({count - 20} more)" if count > 20 else ""
                print(f"  commits to review for push (vs {compare_label}; {count} total, hashes only): {shown}{suffix}")
        elif not status["upstream"] and branch == base and branch not in ("(unborn)", "(detached)"):
            # With no tracking ref, there is no safe basis for claiming commits are
            # unpushed. Show recent hashes as review candidates, explicitly not as a
            # proven push set; the user must choose the destination/range.
            _, hashes, _ = git(repo, "rev-list", "--max-count=20", "HEAD")
            _, total, _ = git(repo, "rev-list", "--count", "HEAD")
            count = int(text(total) or "0")
            if count:
                shown = ", ".join(text(hashes).splitlines())
                suffix = f" … ({count - 20} more)" if count > 20 else ""
                print(f"  push review needed (no upstream; recent branch history, NOT proven unpublished; {count} total): {shown}{suffix}")
    print("\nEND INVENTORY — nothing was staged, committed, merged, pushed or deleted.")
    return 2 if errors else 0

if __name__ == "__main__":
    sys.exit(main())
