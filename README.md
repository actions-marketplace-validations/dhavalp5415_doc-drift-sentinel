# 📖 Doc-Drift Sentinel

**An AI agent that verifies your documentation instead of generating it.**

Every repo has docs that quietly rot: a renamed CLI flag, a deleted config key, an env
var nobody reads anymore, an install command that no longer works. Plenty of AI tools
*write* docs — Doc-Drift Sentinel is the opposite: it reads the docs you already have,
extracts every objectively checkable claim, and cross-examines each one against your
actual source tree using Claude. Drift gets reported before your users find it.

## How it works

```
docs (README, docs/**)                 your source tree
        │                                     │
        ▼                                     │
 ① Claim extraction (Claude)                  │
    "supports --verbose flag"                 │
    "reads DATABASE_URL"                      │
    "config key retry.max_attempts"           │
        │                                     │
        ▼                                     ▼
 ② Evidence gathering (local grep + file-tree scan, no tokens spent)
        │
        ▼
 ③ Verification (Claude, adaptive thinking)
    per claim: ok ✅ / drifted ❌ / unverifiable ❓  + cited evidence + suggested fix
        │
        ▼
 ④ Report → job summary, PR comment, action outputs
```

Deterministic checks (e.g. "does this documented file path exist?") are done locally
for free; the model is only consulted where judgment is needed.

## Usage

Add a workflow to the repo you want audited:

```yaml
# .github/workflows/doc-drift.yml
name: Doc-Drift Sentinel
on:
  pull_request:
  schedule:
    - cron: "0 6 * * 1"   # weekly Monday sweep
  workflow_dispatch:

permissions:
  contents: read
  pull-requests: write     # for the PR comment

jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: <your-username>/doc-drift-sentinel@v1
        with:
          anthropic_api_key: ${{ secrets.ANTHROPIC_API_KEY }}
```

Then add your Anthropic API key as the `ANTHROPIC_API_KEY` repository secret
(**Settings → Secrets and variables → Actions**).

## Inputs

| Input | Default | Description |
|---|---|---|
| `anthropic_api_key` | *(required)* | Anthropic API key |
| `model` | `claude-opus-4-8` | Claude model to use |
| `docs` | `README.md,docs/**/*.md` | Comma-separated globs of docs to audit |
| `code_paths` | `.` | Comma-separated source roots to check against |
| `max_claims` | `60` | Cap on claims verified per run (cost control) |
| `fail_on_drift` | `false` | Fail the job when drift is found |
| `comment_on_pr` | `true` | Post/update the report as a PR comment |
| `github_token` | `${{ github.token }}` | Token used for the PR comment |

## Outputs

| Output | Description |
|---|---|
| `drift_count` | Number of drifted claims found |
| `report_path` | Path to the generated `docdrift-report.md` |

## What counts as a "claim"

Only things that can be checked against the source tree: CLI flags and commands,
environment variables, file paths, API/function signatures, config keys, install
commands, code examples that call the project's own code, and stated dependencies.
Marketing prose, opinions, and claims about external services are skipped.

## Running locally

```bash
pip install "anthropic>=0.92.0" "pydantic>=2.0"
export ANTHROPIC_API_KEY=sk-ant-...
PYTHONPATH=src python -m docdrift
```

Useful env vars: `DOCDRIFT_DOCS`, `DOCDRIFT_CODE_PATHS`, `DOCDRIFT_MODEL`,
`DOCDRIFT_MAX_CLAIMS`. The report is written to `docdrift-report.md`.

## Cost

One extraction call per doc file plus one verification call per ~8 claims. A typical
repo (one README, ~30 claims) runs in about 5 API calls. Use `max_claims` to cap spend,
or set `model` to a cheaper model if you prefer.

## License

MIT
