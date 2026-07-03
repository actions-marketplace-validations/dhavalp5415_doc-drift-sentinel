"""Unit tests for the markdown report builders."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from docdrift.models import Claim, FixPatch, FixResult, Verdict
from docdrift.report import build_fix_section, build_report


def make_claim(**kwargs) -> Claim:
    defaults = dict(category="cli_flag", claim="supports --verbose",
                    quote="use `--verbose`", source_file="README.md",
                    search_terms=["--verbose"])
    defaults.update(kwargs)
    return Claim(**defaults)


def make_result(status="applied", **kwargs) -> FixResult:
    patch = FixPatch(file="README.md", old_text="--verbose", new_text="--debug",
                     rationale="flag renamed in cli.py", claim_index=0)
    return FixResult(patch=patch, status=status, **kwargs)


class TestBuildReport:
    def test_counts(self):
        claims = [make_claim(), make_claim(claim="reads DATABASE_URL"),
                  make_claim(claim="has config.yml")]
        verdicts = [
            Verdict(claim_index=0, status="ok", evidence="found"),
            Verdict(claim_index=1, status="drifted", evidence="renamed",
                    suggested_fix="use DB_CONNECTION_STRING"),
            Verdict(claim_index=2, status="unverifiable", evidence="unclear"),
        ]
        md, drift_count = build_report(claims, verdicts)
        assert drift_count == 1
        assert "**1 ok**" in md and "**1 drifted**" in md and "**1 unverifiable**" in md
        assert "Suggested fix" in md

    def test_no_drift_message(self):
        claims = [make_claim()]
        verdicts = [Verdict(claim_index=0, status="ok", evidence="found")]
        md, drift_count = build_report(claims, verdicts)
        assert drift_count == 0
        assert "No documentation drift detected" in md

    def test_missing_verdict_skipped(self):
        md, drift_count = build_report([make_claim()], [])
        assert drift_count == 0


class TestBuildFixSection:
    def test_counts_and_statuses(self):
        results = [
            make_result("applied", self_check="ok"),
            make_result("reverted", reason="self-check failed: still wrong"),
            make_result("rejected", reason="old_text was not found verbatim in the file"),
        ]
        md = build_fix_section(results, "pr", pr_url="https://github.com/x/y/pull/1")
        assert "**1 applied**" in md
        assert "**1 reverted after self-check**" in md
        assert "**1 rejected**" in md
        assert "https://github.com/x/y/pull/1" in md
        assert "self-check: ok" in md

    def test_dry_run_mentions_patch_file(self):
        md = build_fix_section([make_result("applied")], "dry_run")
        assert "docdrift-fixes.patch" in md

    def test_diff_included(self):
        md = build_fix_section([make_result("applied")], "dry_run",
                               diff="--- a/README.md\n+++ b/README.md\n")
        assert "```diff" in md and "a/README.md" in md

    def test_note(self):
        md = build_fix_section([], "pr", note="No confident fixes could be generated.")
        assert "No confident fixes" in md
