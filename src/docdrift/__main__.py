"""Doc-Drift Sentinel entry point.

Environment variables (set by action.yml, overridable locally):
  ANTHROPIC_API_KEY        required
  DOCDRIFT_MODEL           default claude-opus-4-8
  DOCDRIFT_DOCS            comma-separated globs, default "README.md,docs/**/*.md"
  DOCDRIFT_CODE_PATHS      comma-separated roots, default "."
  DOCDRIFT_MAX_CLAIMS      default 60
  DOCDRIFT_FAIL_ON_DRIFT   "true"/"false", default false
  DOCDRIFT_COMMENT_ON_PR   "true"/"false", default true
"""

import glob
import logging
import os
import sys
from pathlib import Path

from anthropic import Anthropic

from . import context, extractor, github_io, report, verifier
from .models import Verdict

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("docdrift")

REPORT_PATH = "docdrift-report.md"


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
    claims = []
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
