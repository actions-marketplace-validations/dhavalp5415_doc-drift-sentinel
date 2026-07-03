"""Unit tests for evidence gathering and recheck-claim building."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from docdrift import context
from docdrift.fixer import _terms_from_text, build_recheck_claims
from docdrift.models import Claim, FixPatch, FixResult


def make_claim(**kwargs) -> Claim:
    defaults = dict(category="env_var", claim="reads MY_VAR", quote="set MY_VAR",
                    source_file="README.md", search_terms=["MY_VAR"])
    defaults.update(kwargs)
    return Claim(**defaults)


class TestCollectCodeFiles:
    def test_skips_git_and_binaries(self, tmp_path):
        (tmp_path / ".git").mkdir()
        (tmp_path / ".git" / "config").write_text("x")
        (tmp_path / "app.py").write_text("import os")
        (tmp_path / "logo.png").write_bytes(b"\x89PNG")
        files = context.collect_code_files([str(tmp_path)])
        names = {f.name for f in files}
        assert "app.py" in names
        assert "config" not in names
        assert "logo.png" not in names

    def test_missing_root_ok(self):
        assert context.collect_code_files(["definitely/not/here"]) == []

    def test_skips_own_artifacts(self, tmp_path):
        (tmp_path / "docdrift-report.md").write_text("old report")
        (tmp_path / "docdrift-fixes.patch").write_text("old patch")
        (tmp_path / "app.py").write_text("import os")
        names = {f.name for f in context.collect_code_files([str(tmp_path)])}
        assert names == {"app.py"}


class TestGatherContext:
    def test_finds_snippet(self, tmp_path):
        f = tmp_path / "app.py"
        f.write_text("import os\nurl = os.environ['MY_VAR']\nprint(url)\n")
        ctx = context.gather_context(make_claim(), [f])
        assert "MY_VAR" in ctx
        assert "app.py" in ctx

    def test_no_match_message(self, tmp_path):
        f = tmp_path / "app.py"
        f.write_text("print('hello')\n")
        ctx = context.gather_context(make_claim(search_terms=["ZZZ_NOPE"]), [f])
        assert "no matches" in ctx


class TestPathPrecheck:
    def test_existing_path(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "config.yml").write_text("a: 1")
        claim = make_claim(category="file_path", search_terms=["config.yml"])
        assert context.path_exists_precheck(claim) is True

    def test_missing_path(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        claim = make_claim(category="file_path", search_terms=["gone.yml"])
        assert context.path_exists_precheck(claim) is False

    def test_non_path_category(self):
        assert context.path_exists_precheck(make_claim(category="env_var")) is None


class TestRecheckClaims:
    def test_terms_extraction(self):
        terms = _terms_from_text("Use `--debug` and set DB_CONNECTION_STRING via --log-level")
        assert "--debug" in terms
        assert "DB_CONNECTION_STRING" in terms
        assert "--log-level" in terms

    def test_recheck_replacement(self):
        patch = FixPatch(file="README.md", old_text="`--verbose`", new_text="`--debug`",
                         rationale="renamed", claim_index=3)
        orig = make_claim(category="cli_flag", search_terms=["--verbose"])
        [claim] = build_recheck_claims([FixResult(patch=patch, status="applied")], {3: orig})
        assert "--debug" in claim.search_terms  # searches for the NEW identifier
        assert claim.source_file == "README.md"
        assert "corrected" in claim.claim

    def test_recheck_deletion(self):
        patch = FixPatch(file="README.md", old_text="old sentence\n", new_text="",
                         rationale="feature removed", claim_index=0)
        orig = make_claim()
        [claim] = build_recheck_claims([FixResult(patch=patch, status="applied")], {0: orig})
        assert claim.quote == "(text removed)"
        assert "removed" in claim.claim
