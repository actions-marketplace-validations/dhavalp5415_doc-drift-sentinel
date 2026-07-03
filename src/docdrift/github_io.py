"""GitHub Actions integration: step summary, outputs, PR comments. Stdlib only."""

import json
import logging
import os
import urllib.request

log = logging.getLogger("docdrift")

COMMENT_MARKER = "<!-- doc-drift-sentinel -->"


def write_step_summary(markdown: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(markdown + "\n")


def set_output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def _api(method: str, url: str, token: str, body: dict | None = None) -> dict | list:
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, data=data, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _pr_number() -> int | None:
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    if not event_path or not os.path.exists(event_path):
        return None
    with open(event_path, encoding="utf-8") as f:
        event = json.load(f)
    pr = event.get("pull_request")
    return pr.get("number") if pr else None


def comment_on_pr(markdown: str) -> bool:
    """Post (or update) the report as a PR comment. Returns True on success."""
    token = os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    number = _pr_number()
    if not (token and repo and number):
        log.info("not a pull_request run or missing token; skipping PR comment")
        return False

    body = f"{COMMENT_MARKER}\n{markdown}"
    base = f"https://api.github.com/repos/{repo}/issues/{number}/comments"
    try:
        existing = _api("GET", f"{base}?per_page=100", token)
        for comment in existing:
            if COMMENT_MARKER in (comment.get("body") or ""):
                _api(
                    "PATCH",
                    f"https://api.github.com/repos/{repo}/issues/comments/{comment['id']}",
                    token,
                    {"body": body},
                )
                log.info("updated existing PR comment")
                return True
        _api("POST", base, token, {"body": body})
        log.info("posted new PR comment")
        return True
    except Exception as exc:  # network/permission errors shouldn't fail the audit
        log.warning("could not post PR comment: %s", exc)
        return False
