"""Stage 5: generate exact doc patches for drifted claims (AI proposes, never edits).

Also builds the synthetic "re-check" claims used by the self-verification loop.
"""

import logging
import re

from anthropic import Anthropic

from .models import Claim, FixPatch, FixPatchList, FixResult, Verdict
from .patcher import norm_path

log = logging.getLogger("docdrift")

FIX_SYSTEM = """\
You are the repair stage of Doc-Drift Sentinel. You receive one documentation file \
plus a list of claims from it that were verified as DRIFTED against the repository's \
code, each with the verification evidence and a suggested fix.

For each claim you can fix confidently, produce one patch:

- old_text: copied VERBATIM from the document — exact characters, whitespace, \
backticks, and punctuation included. It must occur exactly once in the document; if \
the text you want to change appears multiple times, extend old_text with surrounding \
context until it is unique.
- new_text: the corrected replacement. Change ONLY what the evidence supports. \
Preserve the document's tone, formatting, markdown structure, and everything \
unrelated to the drift. To delete an obsolete statement entirely, make new_text the \
empty string (extend old_text to cover the whole obsolete sentence or line).
- rationale: one sentence tying the edit to the cited evidence.
- claim_index: the index shown for the claim you are fixing.

Rules:
- Minimal-span edits only. Never rewrite paragraphs, fix style, or touch text that \
is not part of a listed drifted claim.
- If the correct fix is unclear from the evidence, OMIT that claim rather than guess.
- One patch per claim at most.
"""


def generate_fixes(
    client: Anthropic,
    model: str,
    drifted: list[tuple[int, Claim, Verdict]],
    doc_texts: dict[str, str],
) -> list[FixPatch]:
    """One structured-output call per doc file that has drifted claims."""
    by_file: dict[str, list[tuple[int, Claim, Verdict]]] = {}
    for idx, claim, verdict in drifted:
        by_file.setdefault(norm_path(claim.source_file), []).append((idx, claim, verdict))

    patches: list[FixPatch] = []
    for doc_key, group in by_file.items():
        text = doc_texts.get(doc_key)
        if text is None:
            log.warning("no document text for %s; skipping its fixes", doc_key)
            continue

        claim_lines = []
        valid_indices = set()
        for idx, claim, verdict in group:
            valid_indices.add(idx)
            claim_lines.append(
                f"\n## Drifted claim {idx}\n"
                f"- claim: {claim.claim}\n"
                f"- doc quote: {claim.quote}\n"
                f"- why it drifted: {verdict.evidence}\n"
                f"- suggested fix: {verdict.suggested_fix or '(none given)'}\n"
            )

        response = client.messages.parse(
            model=model,
            max_tokens=16000,
            thinking={"type": "adaptive"},
            system=FIX_SYSTEM,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Documentation file: `{doc_key}`\n\n"
                        "-----BEGIN DOCUMENT-----\n"
                        f"{text}\n"
                        "-----END DOCUMENT-----\n"
                        + "".join(claim_lines)
                        + "\nProduce the patches."
                    ),
                }
            ],
            output_format=FixPatchList,
        )
        parsed = response.parsed_output
        if parsed is None:
            log.warning("fix generation returned no parseable output for %s", doc_key)
            continue
        for patch in parsed.patches:
            if patch.claim_index not in valid_indices:
                log.warning("dropping patch with unknown claim_index %d", patch.claim_index)
                continue
            patch.file = doc_key  # trust our own path, not the model's echo
            patches.append(patch)
        log.info("generated %d patch(es) for %s", len(parsed.patches), doc_key)
    return patches


def _terms_from_text(text: str) -> list[str]:
    """Pull identifier-ish tokens out of corrected text for evidence search."""
    terms = re.findall(r"`([^`\n]+)`", text)                 # backticked spans
    terms += re.findall(r"--[\w][\w-]+", text)               # CLI flags
    terms += re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", text)     # ENV_VAR style
    seen: list[str] = []
    for t in terms:
        t = t.strip()
        if t and t not in seen:
            seen.append(t)
    return seen


def build_recheck_claims(
    applied: list[FixResult], claim_by_index: dict[int, Claim]
) -> list[Claim]:
    """Synthetic claims that let the v1 verifier double-check each applied fix."""
    rechecks: list[Claim] = []
    for result in applied:
        patch = result.patch
        orig = claim_by_index[patch.claim_index]
        new_text = patch.new_text.strip()
        if new_text:
            statement = (
                "The documentation was just corrected and now states: "
                f"{new_text!r}. Verify this corrected statement is consistent with the code."
            )
            quote = new_text[:500]
        else:
            statement = (
                "An outdated documentation statement was removed entirely: "
                f"{patch.old_text.strip()[:300]!r}. Verify that removal is correct, i.e. "
                "the code no longer supports what that text described."
            )
            quote = "(text removed)"
        terms = _terms_from_text(patch.new_text) + list(orig.search_terms)
        deduped = []
        for t in terms:
            if t not in deduped:
                deduped.append(t)
        rechecks.append(
            Claim(
                category=orig.category,
                claim=statement,
                quote=quote,
                source_file=orig.source_file,
                search_terms=deduped[:5],
            )
        )
    return rechecks
