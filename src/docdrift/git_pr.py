"""Stage 8 delivery for fix_mode=pr: agent-owned branch, commit, push, PR.

Safety properties:
- Only the configured fix branch is ever created/force-pushed (agent-owned).
- Only the audited doc files are written and staged.
- The original checkout is always restored, even on failure.
- REST calls reuse the same authenticated helper as github_io.
"""

import logging
import os
import subprocess
from pathlib import Path

from .github_io import _api

log = logging.getLogger("docdrift")

BOT_NAME = "doc-drift-sentinel[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
PR_BODY_LIMIT = 60_000  # GitHub caps bodies at 65536 chars


def _git(*args: str) -> str:
    proc = subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True, encoding="utf-8"
    )
    return proc.stdout


def commit_and_push(branch: str, files: dict[str, str], message: str, push: bool = True) -> bool:
    """Write fixed docs on an agent-owned branch and (optionally) push it.

    `files` maps repo-relative path -> final rendered content. Returns True if a
    commit was created. The previous checkout is restored before returning.
    """
    head = _git("rev-parse", "--abbrev-ref", "HEAD").strip()
    if head == "HEAD":  # detached (typical for PR-event checkouts)
        head = _git("rev-parse", "HEAD").strip()

    _git("config", "user.name", os.environ.get("GIT_AUTHOR_NAME", BOT_NAME))
    _git("config", "user.email", os.environ.get("GIT_AUTHOR_EMAIL", BOT_EMAIL))
    _git("checkout", "-B", branch)
    try:
        for path, content in files.items():
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "w", encoding="utf-8", newline="") as f:
                f.write(content)
        _git("add", "--", *files.keys())
        staged = subprocess.run(
            ["git", "diff", "--cached", "--quiet"], capture_output=True
        )
        if staged.returncode == 0:
            log.info("no staged changes on %s; nothing to commit", branch)
            return False
        _git("commit", "-m", message)
        if push:
            _git("push", "--force", "origin", branch)
            log.info("pushed fixes to origin/%s", branch)
        return True
    finally:
        _git("checkout", head)
        # If we failed before committing, the written files would survive the
        # checkout as dirty state — restore them to HEAD unconditionally
        # (a no-op on the success path, where the tree is already clean).
        subprocess.run(["git", "checkout", "--", *files.keys()], capture_output=True)


def open_or_update_pr(branch: str, title: str, body: str) -> str | None:
    """Open (or update) the fix PR against the repo's default branch."""
    token = os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not (token and repo):
        log.info("GITHUB_TOKEN/GITHUB_REPOSITORY missing; skipping PR creation")
        return None
    if len(body) > PR_BODY_LIMIT:
        body = body[:PR_BODY_LIMIT] + "\n\n*(truncated — full report in the job summary)*"

    owner = repo.split("/")[0]
    base_url = f"https://api.github.com/repos/{repo}"
    try:
        default_branch = _api("GET", base_url, token)["default_branch"]
        existing = _api(
            "GET", f"{base_url}/pulls?state=open&head={owner}:{branch}", token
        )
        if existing:
            pr = existing[0]
            _api("PATCH", f"{base_url}/pulls/{pr['number']}", token,
                 {"title": title, "body": body})
            log.info("updated existing fix PR #%d", pr["number"])
            return pr["html_url"]
        pr = _api("POST", f"{base_url}/pulls", token,
                  {"title": title, "body": body, "head": branch, "base": default_branch})
        log.info("opened fix PR #%d", pr["number"])
        return pr["html_url"]
    except Exception as exc:  # PR failure must not fail the audit
        log.warning("could not open/update fix PR: %s", exc)
        return None
