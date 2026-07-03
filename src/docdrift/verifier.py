"""Pass 2: verify batches of claims against gathered code context."""

import logging

from anthropic import Anthropic

from .models import Claim, Verdict, VerdictList

log = logging.getLogger("docdrift")

BATCH_SIZE = 8

VERIFY_SYSTEM = """\
You are the verification stage of Doc-Drift Sentinel. You receive claims extracted \
from a repository's documentation, each with code snippets found by searching the \
repository for the claim's key identifiers, plus a listing of the repository's files.

For each claim, decide:

- "ok" — the code evidence is consistent with the claim.
- "drifted" — the code contradicts the claim: the flag/function/env var/path/key does \
not exist, has a different name or signature, or behaves differently than documented. \
A claim about something that should clearly appear in the code but has zero matches \
anywhere is drifted.
- "unverifiable" — the evidence is genuinely insufficient to judge either way \
(e.g. behavior claims that need runtime testing, or the relevant code may live in \
files too large to search). Use this sparingly.

Rules:
- Judge only against the provided evidence and file listing. Do not assume code exists \
that you cannot see.
- `evidence` must cite the specific file/line or the absence of matches that justifies \
the verdict, in one or two sentences.
- For "drifted" claims, `suggested_fix` must say concretely how to fix the doc (or note \
if the code, not the doc, looks wrong).
- Return exactly one verdict per claim, using the claim_index given.
"""


def _format_batch(claims: list[tuple[int, Claim, str]], tree: str) -> str:
    parts = [
        "Repository file listing (truncated):\n",
        tree,
        "\n\n=== CLAIMS TO VERIFY ===\n",
    ]
    for idx, claim, ctx in claims:
        parts.append(
            f"\n## Claim {idx}\n"
            f"- category: {claim.category}\n"
            f"- source doc: {claim.source_file}\n"
            f"- claim: {claim.claim}\n"
            f"- doc quote: {claim.quote}\n"
            f"- code evidence:\n{ctx}\n"
        )
    return "".join(parts)


def verify_claims(
    client: Anthropic,
    model: str,
    indexed_claims: list[tuple[int, Claim, str]],
    tree: str,
) -> list[Verdict]:
    """Verify claims in batches; returns verdicts keyed by claim_index."""
    verdicts: list[Verdict] = []
    for start in range(0, len(indexed_claims), BATCH_SIZE):
        batch = indexed_claims[start : start + BATCH_SIZE]
        response = client.messages.parse(
            model=model,
            max_tokens=16000,
            thinking={"type": "adaptive"},
            system=VERIFY_SYSTEM,
            messages=[{"role": "user", "content": _format_batch(batch, tree)}],
            output_format=VerdictList,
        )
        parsed = response.parsed_output
        if parsed is None:
            log.warning("verification batch starting at %d returned no output", start)
            continue
        wanted = {idx for idx, _, _ in batch}
        for v in parsed.verdicts:
            if v.claim_index in wanted:
                verdicts.append(v)
                wanted.discard(v.claim_index)
        for missing in wanted:
            verdicts.append(
                Verdict(
                    claim_index=missing,
                    status="unverifiable",
                    evidence="The verifier did not return a verdict for this claim.",
                )
            )
        log.info("verified batch %d-%d", start, start + len(batch) - 1)
    return verdicts
