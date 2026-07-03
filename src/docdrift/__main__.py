"""Doc-Drift Sentinel entry point.

Environment variables (set by action.yml, overridable locally):
  ANTHROPIC_API_KEY        required
  DOCDRIFT_MODEL           default claude-opus-4-8
  DOCDRIFT_DOCS            comma-separated globs, default "README.md,docs/**/*.md"
  DOCDRIFT_CODE_PATHS      comma-separated roots, default "."
  DOCDRIFT_MAX_CLAIMS      default 60
  DOCDRIFT_FAIL_ON_DRIFT   "true"/"false", default false
  DOCDRIFT_COMMENT_ON_PR   "true"/"false", default true
  DOCDRIFT_FIX_MODE        "off" | "dry_run" | "pr", default off
  DOCDRIFT_MAX_FIXES       default 20
  DOCDRIFT_FIX_BRANCH      default "docdrift/fixes"
"""

import glob
import logging
import os
import sys
from pathlib import Path

from anthropic import Anthropic

from . import context, extractor, fixer, git_pr, github_io, patcher, report, verifier
from .models import Claim, Verdict

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("docdrift")

# Windows consoles often default to a legacy codepage (cp1252) that cannot
# print the emoji in the report; never let console encoding crash the run.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPORT_PATH = "docdrift-report.md"
PATCH_PATH = "docdrift-fixes.patch"


def _env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes")


def _find_docs(patterns: str) -> list[Path]:
    docs: list[Path] = []
    seen: set[Path] = set()
    for pattern in patterns.split(","):
        pattern = pattern.strip()
        if not pattern:
            continue
        for match in glob.glob(pattern, recursive=True):
            p = Path(match)
            rp = p.resolve()
            if p.is_file() and rp not in seen:
                seen.add(rp)
                docs.append(p)
    return docs


def _run_fix_phase(
    client: Anthropic,
    model: str,
    claims: list[Claim],
    verdicts: list[Verdict],
    docs: list[Path],
    code_files: list[Path],
    tree: str,
    fix_mode: str,
    max_fixes: int,
    fix_branch: str,
) -> tuple[str, str | None]:
    """Generate, apply, self-verify, and deliver fixes. Returns (markdown, pr_url)."""
    by_index = {v.claim_index: v for v in verdicts}
    drifted = [
        (i, claims[i], by_index[i])
        for i in sorted(by_index)
        if 0 <= i < len(claims) and by_index[i].status == "drifted"
    ]
    if not drifted:
        return "", None
    if len(drifted) > max_fixes:
        log.info("capping fixes at %d of %d drifted claims", max_fixes, len(drifted))
        drifted = drifted[:max_fixes]

    # Read the audited docs with line-ending preservation for exact round-trips
    doc_texts: dict[str, str] = {}
    crlf: dict[str, bool] = {}
    doc_paths: dict[str, Path] = {}
    for d in docs:
        key = patcher.norm_path(str(d))
        doc_texts[key], crlf[key] = patcher.read_doc(d)
        doc_paths[key] = d

    # Stage 5: AI proposes patches; Stage 6: deterministic application
    patches = fixer.generate_fixes(client, model, drifted, doc_texts)
    if not patches:
        return report.build_fix_section([], fix_mode,
                                        note="No confident fixes could be generated."), None
    results, new_docs = patcher.apply_patches(patches, doc_texts)

    # Stage 7: self-verification — re-check every applied fix against the code
    applied = [r for r in results if r.status == "applied"]
    if applied:
        claim_by_index = {i: c for i, c, _ in drifted}
        rechecks = fixer.build_recheck_claims(applied, claim_by_index)
        indexed = [(j, c, context.gather_context(c, code_files)) for j, c in enumerate(rechecks)]
        for rv in verifier.verify_claims(client, model, indexed, tree):
            if not (0 <= rv.claim_index < len(applied)):
                continue
            result = applied[rv.claim_index]
            if rv.status == "drifted":
                result.status = "reverted"
                result.reason = f"self-check failed: {rv.evidence}"
            else:
                result.self_check = rv.status
        # Rebuild final texts from only the surviving patches (clean re-apply)
        surviving = [r.patch for r in results if r.status == "applied"]
        reapplied, new_docs = patcher.apply_patches(surviving, doc_texts)
        for r2 in reapplied:
            if r2.status != "applied":
                for r in results:
                    if r.patch is r2.patch:
                        r.status = "rejected"
                        r.reason = f"could not re-apply after reverts: {r2.reason}"

    diff = patcher.combined_diff(doc_texts, new_docs)
    changed = {k: new_docs[k] for k in new_docs if new_docs[k] != doc_texts[k]}
    if not changed:
        return report.build_fix_section(results, fix_mode,
                                        note="No fixes survived validation and self-check."), None

    # Stage 8: delivery
    note = None
    pr_url = None
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    if fix_mode == "pr" and event in ("pull_request", "pull_request_target"):
        note = ("Run was triggered by a pull_request event, so no fix PR was opened; "
                "the proposed patch is attached below instead. Use a schedule/push/"
                "workflow_dispatch trigger for automatic fix PRs.")
        fix_mode = "dry_run"

    if fix_mode == "dry_run":
        Path(PATCH_PATH).write_text(diff, encoding="utf-8")
        github_io.set_output("fix_patch_path", PATCH_PATH)
    elif fix_mode == "pr":
        rendered = {k: patcher.render_doc(v, crlf[k]) for k, v in changed.items()}
        files = {str(doc_paths[k]).replace("\\", "/"): v for k, v in rendered.items()}
        committed = git_pr.commit_and_push(
            fix_branch, files, "docs: fix drifted documentation (Doc-Drift Sentinel)"
        )
        if committed:
            body_fixes = report.build_fix_section(results, fix_mode, diff=diff)
            pr_url = git_pr.open_or_update_pr(
                fix_branch,
                "docs: fix documentation drift (Doc-Drift Sentinel)",
                "Automated documentation fixes. Every change was generated from "
                "verified drift evidence and re-checked against the code before "
                "this PR was opened. Please review and merge.\n\n" + body_fixes,
            )
            if pr_url:
                github_io.set_output("fix_pr_url", pr_url)
        else:
            note = "Fix branch had no changes to commit."

    return report.build_fix_section(results, fix_mode, pr_url=pr_url, note=note, diff=diff), pr_url


def main() -> int:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log.error("ANTHROPIC_API_KEY is not set")
        return 2

    model = os.environ.get("DOCDRIFT_MODEL", "claude-opus-4-8")
    doc_patterns = os.environ.get("DOCDRIFT_DOCS", "README.md,docs/**/*.md")
    code_paths = [p.strip() for p in os.environ.get("DOCDRIFT_CODE_PATHS", ".").split(",") if p.strip()]
    max_claims = int(os.environ.get("DOCDRIFT_MAX_CLAIMS", "60"))
    fail_on_drift = _env_bool("DOCDRIFT_FAIL_ON_DRIFT", False)
    comment_on_pr = _env_bool("DOCDRIFT_COMMENT_ON_PR", True)
    fix_mode = os.environ.get("DOCDRIFT_FIX_MODE", "off").strip().lower()
    max_fixes = int(os.environ.get("DOCDRIFT_MAX_FIXES", "20"))
    fix_branch = os.environ.get("DOCDRIFT_FIX_BRANCH", "docdrift/fixes")
    if fix_mode not in ("off", "dry_run", "pr"):
        log.warning("unknown fix_mode %r; falling back to 'off'", fix_mode)
        fix_mode = "off"

    client = Anthropic()

    docs = _find_docs(doc_patterns)
    if not docs:
        log.warning("no documentation files matched %r — nothing to audit", doc_patterns)
        github_io.set_output("drift_count", "0")
        return 0
    log.info("auditing %d doc file(s): %s", len(docs), ", ".join(str(d) for d in docs))

    doc_set = {str(d).replace("\\", "/") for d in docs}
    code_files = context.collect_code_files(code_paths, exclude=doc_set)
    tree = context.file_tree_summary(code_files)
    log.info("searchable code files: %d", len(code_files))

    # Pass 1: extract claims
    claims: list[Claim] = []
    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="ignore")
        claims.extend(extractor.extract_claims(client, model, str(doc), text))
        if len(claims) >= max_claims:
            claims = claims[:max_claims]
            log.info("claim cap (%d) reached; skipping remaining docs", max_claims)
            break

    if not claims:
        log.info("no verifiable claims found")
        github_io.set_output("drift_count", "0")
        github_io.write_step_summary(
            "## 📖 Doc-Drift Sentinel report\n\nNo verifiable claims found in the docs."
        )
        return 0

    # Deterministic pre-checks (free), then LLM verification for the rest
    verdicts: list[Verdict] = []
    to_verify = []
    for i, claim in enumerate(claims):
        pre = context.path_exists_precheck(claim)
        if pre is True:
            verdicts.append(
                Verdict(claim_index=i, status="ok", evidence="Path exists in the repository (deterministic check).")
            )
        else:
            to_verify.append((i, claim, context.gather_context(claim, code_files)))

    # Pass 2: verify against code context
    verdicts.extend(verifier.verify_claims(client, model, to_verify, tree))

    markdown, drift_count = report.build_report(claims, verdicts)

    # Stages 5-8: repair (never allowed to break detection)
    pr_url = None
    if fix_mode != "off" and drift_count:
        try:
            fix_section, pr_url = _run_fix_phase(
                client, model, claims, verdicts, docs, code_files, tree,
                fix_mode, max_fixes, fix_branch,
            )
        except Exception:
            log.exception("fix phase failed; delivering detection-only report")
            fix_section = (
                "### 🔧 Repair mode\n\nThe repair phase hit an unexpected error; "
                "no repository files were changed. See the job log for details."
            )
        if fix_section:
            markdown = markdown + "\n" + fix_section

    Path(REPORT_PATH).write_text(markdown, encoding="utf-8")
    print("\n" + markdown + "\n")

    github_io.write_step_summary(markdown)
    github_io.set_output("drift_count", str(drift_count))
    github_io.set_output("report_path", REPORT_PATH)
    if comment_on_pr:
        github_io.comment_on_pr(markdown)

    if drift_count and fail_on_drift:
        log.error("%d drifted claim(s) found and fail_on_drift is enabled", drift_count)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
