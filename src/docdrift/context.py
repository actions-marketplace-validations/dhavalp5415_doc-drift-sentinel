"""Gather code context for claims: repo file tree + grep-like snippet search.

Pure stdlib so the action has no dependencies beyond the Anthropic SDK.
"""

import logging
import os
import re
from pathlib import Path

from .models import Claim

log = logging.getLogger("docdrift")

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    "dist", "build", ".next", ".nuxt", "target", "vendor", ".tox", ".mypy_cache",
    ".pytest_cache", "coverage", ".idea", ".vscode",
}
# The agent's own artifacts must never count as code evidence
SKIP_FILES = {"docdrift-report.md", "docdrift-fixes.patch"}
BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz",
    ".tar", ".whl", ".exe", ".dll", ".so", ".dylib", ".woff", ".woff2", ".ttf",
    ".mp3", ".mp4", ".lock",
}
MAX_FILE_BYTES = 512_000
SNIPPET_CONTEXT_LINES = 3
MAX_SNIPPETS_PER_CLAIM = 6
PER_TERM_SNIPPETS = 2
MAX_TREE_ENTRIES = 400

# Source files are searched before configs/scripts so that generic terms
# (e.g. the flag "-v") surface real definitions instead of build-file noise.
CODE_EXTS = {
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".go", ".rb", ".java", ".rs",
    ".c", ".h", ".cpp", ".hpp", ".cs", ".php", ".swift", ".kt", ".scala",
    ".sh", ".ps1", ".pl", ".lua", ".ex", ".exs",
}


def collect_code_files(roots: list[str], exclude: set[str] | None = None) -> list[Path]:
    """Walk the given roots and return searchable text files."""
    exclude = exclude or set()
    files: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        root_path = Path(root)
        if not root_path.exists():
            continue
        if root_path.is_file():
            files.append(root_path)
            continue
        for dirpath, dirnames, filenames in os.walk(root_path):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                if name in SKIP_FILES:
                    continue
                p = Path(dirpath) / name
                rp = p.resolve()
                if rp in seen:
                    continue
                seen.add(rp)
                if p.suffix.lower() in BINARY_EXTS:
                    continue
                if str(p).replace("\\", "/") in exclude:
                    continue
                try:
                    if p.stat().st_size > MAX_FILE_BYTES:
                        continue
                except OSError:
                    continue
                files.append(p)
    # Stable sort: real source files first, everything else after
    files.sort(key=lambda p: 0 if p.suffix.lower() in CODE_EXTS else 1)
    return files


def file_tree_summary(files: list[Path]) -> str:
    """A truncated flat listing of repo files, for orientation."""
    rels = sorted(str(f).replace("\\", "/").lstrip("./") for f in files)
    if len(rels) > MAX_TREE_ENTRIES:
        rels = rels[:MAX_TREE_ENTRIES] + [f"... ({len(rels) - MAX_TREE_ENTRIES} more files)"]
    return "\n".join(rels)


def _term_pattern(needle: str) -> re.Pattern:
    """Flag-like terms (-v, --debug) must match as whole tokens, not substrings,
    so that '-v' does not match inside 'python-dotenv' or 'setup-v2'."""
    escaped = re.escape(needle)
    if needle.startswith("-"):
        return re.compile(r"(?<![\w-])" + escaped + r"(?![\w-])", re.IGNORECASE)
    return re.compile(escaped, re.IGNORECASE)


def _search_term(term: str, files: list[Path], limit: int) -> list[str]:
    """Find lines containing the term; return up to `limit` formatted snippets."""
    snippets: list[str] = []
    needle = term.strip()
    if len(needle) < 2:
        return snippets
    pattern = _term_pattern(needle)
    for f in files:
        if len(snippets) >= limit:
            break
        try:
            lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            if pattern.search(line):
                lo = max(0, i - SNIPPET_CONTEXT_LINES)
                hi = min(len(lines), i + SNIPPET_CONTEXT_LINES + 1)
                block = "\n".join(f"{n + 1}: {lines[n]}" for n in range(lo, hi))
                rel = str(f).replace("\\", "/").lstrip("./")
                snippets.append(f"--- {rel} (match: {needle}) ---\n{block}")
                break  # one snippet per file per term
    return snippets


def gather_context(claim: Claim, files: list[Path]) -> str:
    """Collect code snippets relevant to one claim.

    Every term gets a fair share of the snippet budget (a single noisy term
    like '-v' must not crowd out the others); leftover budget is then filled
    with the remaining matches.
    """
    terms = [t for t in claim.search_terms[:5] if len(t.strip()) >= 2]
    found = {t: _search_term(t, files, MAX_SNIPPETS_PER_CLAIM) for t in terms}

    snippets: list[str] = []
    seen: set[str] = set()

    def take(candidates: list[str]) -> None:
        for s in candidates:
            if s not in seen and len(snippets) < MAX_SNIPPETS_PER_CLAIM:
                seen.add(s)
                snippets.append(s)

    for t in terms:  # pass 1: fair share
        take(found[t][:PER_TERM_SNIPPETS])
    for t in terms:  # pass 2: fill the rest
        take(found[t][PER_TERM_SNIPPETS:])

    if not snippets:
        return "(no matches found in the codebase for any search term)"
    return "\n\n".join(snippets)


def path_exists_precheck(claim: Claim) -> bool | None:
    """Deterministic check for file_path claims. Returns True/False, or None if unclear."""
    if claim.category != "file_path":
        return None
    candidates = [t for t in claim.search_terms if "/" in t or "." in t]
    if not candidates:
        return None
    for t in candidates:
        t = t.strip().strip("`'\"").lstrip("./")
        if t and Path(t).exists():
            return True
    return False
