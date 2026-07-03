"""Render the drift report and repair section as GitHub-flavored markdown."""

from .models import Claim, FixResult, Verdict

STATUS_EMOJI = {"ok": "✅", "drifted": "❌", "unverifiable": "❓"}


def build_report(claims: list[Claim], verdicts: list[Verdict]) -> tuple[str, int]:
    """Returns (markdown, drift_count)."""
    by_index = {v.claim_index: v for v in verdicts}
    drifted, unverifiable, ok = [], [], []
    for i, claim in enumerate(claims):
        v = by_index.get(i)
        if v is None:
            continue
        bucket = {"drifted": drifted, "unverifiable": unverifiable, "ok": ok}[v.status]
        bucket.append((claim, v))

    lines = [
        "## 📖 Doc-Drift Sentinel report",
        "",
        f"Checked **{len(claims)}** documentation claims against the codebase: "
        f"**{len(ok)} ok**, **{len(drifted)} drifted**, **{len(unverifiable)} unverifiable**.",
        "",
    ]

    if drifted:
        lines += ["### ❌ Drifted claims", ""]
        for claim, v in drifted:
            lines += [
                f"**`{claim.source_file}`** — {claim.claim}",
                f"> {claim.quote}",
                "",
                f"*Why:* {v.evidence}",
            ]
            if v.suggested_fix:
                lines.append(f"*Suggested fix:* {v.suggested_fix}")
            lines.append("")

    if unverifiable:
        lines += ["<details><summary>❓ Unverifiable claims "
                  f"({len(unverifiable)})</summary>", ""]
        for claim, v in unverifiable:
            lines.append(f"- **{claim.source_file}**: {claim.claim} — {v.evidence}")
        lines += ["", "</details>", ""]

    if ok:
        lines += [f"<details><summary>✅ Verified claims ({len(ok)})</summary>", ""]
        for claim, v in ok:
            lines.append(f"- **{claim.source_file}**: {claim.claim}")
        lines += ["", "</details>", ""]

    if not drifted:
        lines.append("No documentation drift detected. 🎉")

    return "\n".join(lines), len(drifted)


def build_fix_section(
    results: list[FixResult],
    mode: str,
    pr_url: str | None = None,
    note: str | None = None,
    diff: str | None = None,
) -> str:
    """Markdown section describing what the repair phase did."""
    applied = [r for r in results if r.status == "applied"]
    reverted = [r for r in results if r.status == "reverted"]
    rejected = [r for r in results if r.status == "rejected"]

    lines = [
        "### 🔧 Repair mode",
        "",
        f"Generated **{len(results)}** patch(es): **{len(applied)} applied**, "
        f"**{len(reverted)} reverted after self-check**, **{len(rejected)} rejected**.",
        "",
    ]
    if note:
        lines += [f"> {note}", ""]

    for r in applied:
        check = f" *(self-check: {r.self_check})*" if r.self_check else ""
        lines.append(f"- ✅ **`{r.patch.file}`** — {r.patch.rationale}{check}")
    for r in reverted:
        lines.append(f"- ↩️ **`{r.patch.file}`** — reverted: {r.reason}")
    for r in rejected:
        lines.append(f"- 🚫 **`{r.patch.file}`** — rejected: {r.reason}")
    lines.append("")

    if pr_url:
        lines += [f"**Fix pull request:** {pr_url}", ""]
    elif mode == "dry_run" and applied:
        lines += ["Patch written to `docdrift-fixes.patch` (dry run — repo untouched).", ""]

    if diff and applied:
        lines += ["<details><summary>Proposed diff</summary>", "", "```diff",
                  diff.rstrip(), "```", "", "</details>", ""]
    return "\n".join(lines)
