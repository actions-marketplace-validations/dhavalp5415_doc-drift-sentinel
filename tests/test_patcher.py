"""Unit tests for the deterministic patching stage (safety-critical)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from docdrift.models import FixPatch
from docdrift.patcher import (
    apply_patches,
    combined_diff,
    norm_path,
    read_doc,
    render_doc,
    unified_diff,
    validate_patch,
)


def make_patch(**kwargs) -> FixPatch:
    defaults = dict(file="README.md", old_text="--verbose", new_text="--debug",
                    rationale="flag renamed", claim_index=0)
    defaults.update(kwargs)
    return FixPatch(**defaults)


DOC = "# Tool\n\nRun with `--verbose` to see logs.\nSet DATABASE_URL first.\n"
DOCS = {"README.md": DOC}


class TestNormPath:
    def test_backslashes(self):
        assert norm_path("docs\\guide.md") == "docs/guide.md"

    def test_leading_dot_slash(self):
        assert norm_path("./README.md") == "README.md"
        assert norm_path("././docs/a.md") == "docs/a.md"

    def test_dotfile_untouched(self):
        assert norm_path(".github/README.md") == ".github/README.md"


class TestValidatePatch:
    def test_valid(self):
        assert validate_patch(make_patch(), DOC) is None

    def test_missing_file(self):
        assert "not one of the audited" in validate_patch(make_patch(), None)

    def test_empty_old_text(self):
        assert "empty" in validate_patch(make_patch(old_text="   "), DOC)

    def test_identical(self):
        assert "identical" in validate_patch(
            make_patch(old_text="--verbose", new_text="--verbose"), DOC)

    def test_not_found(self):
        assert "not found" in validate_patch(make_patch(old_text="--nope"), DOC)

    def test_ambiguous(self):
        doc = "use --x here and --x there\n"
        assert "2 times" in validate_patch(make_patch(old_text="--x"), doc)

    def test_deletion_allowed(self):
        assert validate_patch(
            make_patch(old_text="Set DATABASE_URL first.\n", new_text=""), DOC) is None


class TestApplyPatches:
    def test_single_apply(self):
        results, new_docs = apply_patches([make_patch()], DOCS)
        assert results[0].status == "applied"
        assert "--debug" in new_docs["README.md"]
        assert "--verbose" not in new_docs["README.md"]
        assert DOCS["README.md"] == DOC  # input untouched

    def test_rejected_leaves_file_untouched(self):
        results, new_docs = apply_patches([make_patch(old_text="--nope")], DOCS)
        assert results[0].status == "rejected"
        assert new_docs["README.md"] == DOC

    def test_path_normalization(self):
        results, new_docs = apply_patches([make_patch(file="./README.md")], DOCS)
        assert results[0].status == "applied"
        assert "--debug" in new_docs["README.md"]

    def test_wrong_file_rejected(self):
        results, _ = apply_patches([make_patch(file="OTHER.md")], DOCS)
        assert results[0].status == "rejected"

    def test_sequential_patches_same_file(self):
        p1 = make_patch()
        p2 = make_patch(old_text="DATABASE_URL", new_text="DB_CONNECTION_STRING",
                        claim_index=1)
        results, new_docs = apply_patches([p1, p2], DOCS)
        assert [r.status for r in results] == ["applied", "applied"]
        assert "--debug" in new_docs["README.md"]
        assert "DB_CONNECTION_STRING" in new_docs["README.md"]

    def test_conflicting_second_patch_rejected(self):
        p1 = make_patch()  # removes --verbose
        p2 = make_patch(old_text="--verbose", new_text="--loud", claim_index=1)
        results, new_docs = apply_patches([p1, p2], DOCS)
        assert results[0].status == "applied"
        assert results[1].status == "rejected"
        assert "--debug" in new_docs["README.md"]
        assert "--loud" not in new_docs["README.md"]

    def test_deletion(self):
        p = make_patch(old_text="Set DATABASE_URL first.\n", new_text="")
        results, new_docs = apply_patches([p], DOCS)
        assert results[0].status == "applied"
        assert "DATABASE_URL" not in new_docs["README.md"]

    def test_unicode(self):
        docs = {"README.md": "Prix : 10 € — utilisez `--vérbose`.\n"}
        p = make_patch(old_text="`--vérbose`", new_text="`--débug`")
        results, new_docs = apply_patches([p], docs)
        assert results[0].status == "applied"
        assert "`--débug`" in new_docs["README.md"]


class TestLineEndings:
    def test_crlf_roundtrip(self, tmp_path):
        path = tmp_path / "doc.md"
        path.write_bytes(b"line one\r\nuse --verbose\r\n")
        text, had_crlf = read_doc(path)
        assert had_crlf is True
        assert "\r" not in text
        results, new_docs = apply_patches(
            [make_patch(file=norm_path(str(path)))],
            {norm_path(str(path)): text},
        )
        assert results[0].status == "applied"
        rendered = render_doc(new_docs[norm_path(str(path))], had_crlf)
        assert rendered == "line one\r\nuse --debug\r\n"

    def test_lf_roundtrip(self, tmp_path):
        path = tmp_path / "doc.md"
        path.write_bytes(b"use --verbose\n")
        text, had_crlf = read_doc(path)
        assert had_crlf is False
        assert render_doc(text, had_crlf) == "use --verbose\n"


class TestDiff:
    def test_unified_diff_shape(self):
        d = unified_diff("README.md", DOC, DOC.replace("--verbose", "--debug"))
        assert "a/README.md" in d and "b/README.md" in d
        assert "---" in d and "+++" in d
        assert "-Run with `--verbose`" in d
        assert "+Run with `--debug`" in d

    def test_combined_diff_only_changed(self):
        old = {"a.md": "one\n", "b.md": "two\n"}
        new = {"a.md": "one!\n", "b.md": "two\n"}
        d = combined_diff(old, new)
        assert "a/a.md" in d
        assert "b.md" not in d

    def test_combined_diff_empty_when_no_change(self):
        assert combined_diff(DOCS, dict(DOCS)) == ""
