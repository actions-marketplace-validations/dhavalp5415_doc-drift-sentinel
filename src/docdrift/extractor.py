"""Pass 1: extract verifiable claims from a documentation file."""

import logging

from anthropic import Anthropic

from .models import Claim, ClaimList

log = logging.getLogger("docdrift")

EXTRACT_SYSTEM = """\
You are the extraction stage of Doc-Drift Sentinel, a tool that audits whether a \
repository's documentation still matches its code.

Given one documentation file, extract every claim about THIS repository that can be \
objectively verified against the repository's own source tree. Extract only claims of \
these kinds:

- cli_flag: a documented command-line flag or option (e.g. `--verbose`, `-o FILE`)
- cli_command: a documented command or subcommand of this project's own tool
- env_var: an environment variable the project reads or requires
- file_path: a file or directory in this repo the docs point to
- api_signature: a function/class/method of this project shown with a specific name or signature
- config_key: a configuration key/field the project claims to support
- install_command: how to install or run the project (package name, entry point, script name)
- code_example: a usage snippet that imports or calls this project's own code
- dependency: a specific library/version the docs claim the project uses or requires

Rules:
- Skip marketing prose, opinions, external links, badges, and claims about third-party \
services that cannot be checked in this repo.
- Skip claims about hosted infrastructure, pricing, or anything outside the source tree.
- `quote` must be a short verbatim excerpt from the document containing the claim.
- `search_terms` must be the exact identifiers to look for in the code: flag strings, \
function names, env var names, file paths, config keys. 1-5 terms, most specific first.
- One claim per distinct verifiable fact. Do not duplicate.
"""


def extract_claims(client: Anthropic, model: str, doc_path: str, text: str) -> list[Claim]:
    if not text.strip():
        return []

    # Very large docs: keep the request bounded
    if len(text) > 120_000:
        text = text[:120_000]

    response = client.messages.parse(
        model=model,
        max_tokens=16000,
        system=EXTRACT_SYSTEM,
        messages=[
            {
                "role": "user",
                "content": (
                    f"Documentation file: `{doc_path}`\n\n"
                    "-----BEGIN DOCUMENT-----\n"
                    f"{text}\n"
                    "-----END DOCUMENT-----\n\n"
                    "Extract the verifiable claims."
                ),
            }
        ],
        output_format=ClaimList,
    )

    parsed = response.parsed_output
    if parsed is None:
        log.warning("extraction returned no parseable output for %s", doc_path)
        return []

    claims = []
    for c in parsed.claims:
        c.source_file = doc_path  # trust our own path, not the model's echo
        claims.append(c)
    log.info("extracted %d claims from %s", len(claims), doc_path)
    return claims
