"""Deterministic patching: validate and apply AI-proposed doc fixes.

All functions here are pure (no filesystem writes, no network, no AI) so the
safety-critical logic is fully unit-testable. A patch is applied only when its
`old_text` occurs exactly once in the current document text; anything ambiguous
is rejected, never guessed at.
"""

import difflib
from pathlib import Path

from .models import FixPatch, FixResult


def norm_path(path: str) -> str:
    """Normalize a path for use as a dict key: forward slashes, no leading ./"""
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def read_doc(path: Path) -> tuple[str, bool]:
    """Read a doc preserving its bytes; return (LF-normalized text, had_crlf).

    Patching happens on LF-normalized text (what the model sees); the original
    line-ending style is restored at write time via render_doc().
    """
    with open(path, encoding="utf-8", errors="ignore", newline="") as f:
        raw = f.read()
    had_crlf = "\r\n" in raw
    return raw.replace("\r\n", "\n"), had_crlf


def render_doc(lf_text: str, had_crlf: bool) -> str:
    """Convert patched LF text back to the file's original line-ending style."""
    return lf_text.replace("\n", "\r\n") if had_crlf else lf_text


def validate_patch(patch: FixPatch, doc_text: str | None) -> str | None:
    """Return a rejection reason, or None if the patch is safe to apply."""
    if doc_text is None:
        return "target file is not one of the audited documentation files"
    if not patch.old_text.strip():
        return "old_text is empty"
    if patch.old_text == patch.new_text:
        return "old_text and new_text are identical"
    count = doc_text.count(patch.old_text)
    if count == 0:
        return "old_text was not found verbatim in the file"
    if count > 1:
        return f"old_text occurs {count} times in the file (ambiguous)"
    return None


def apply_patches(
    patches: list[FixPatch], docs: dict[str, str]
) -> tuple[list[FixResult], dict[str, str]]:
    """Apply patches sequentially to in-memory copies of the docs.

    Each patch is validated against the *current* (possibly already patched)
    text, so overlapping or conflicting patches are rejected rather than
    compounding. Returns one FixResult per patch plus the new doc texts.
    """
    new_docs = dict(docs)
    results: list[FixResult] = []
    for patch in patches:
        key = norm_path(patch.file)
        reason = validate_patch(patch, new_docs.get(key))
        if reason:
            results.append(FixResult(patch=patch, status="rejected", reason=reason))
        else:
            new_docs[key] = new_docs[key].replace(patch.old_text, patch.new_text, 1)
            results.append(FixResult(patch=patch, status="applied"))
    return results, new_docs


def unified_diff(path: str, old: str, new: str) -> str:
    """Human-readable unified diff for the dry-run artifact and PR body."""
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )


def combined_diff(old_docs: dict[str, str], new_docs: dict[str, str]) -> str:
    """Diff of every changed doc, sorted by path."""
    parts = []
    for key in sorted(new_docs):
        if key in old_docs and new_docs[key] != old_docs[key]:
            parts.append(unified_diff(key, old_docs[key], new_docs[key]))
    return "".join(parts)
