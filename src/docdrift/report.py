"""Render the drift report as GitHub-flavored markdown."""

from .models import Claim, Verdict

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
