# 📖 Doc-Drift Sentinel

**An AI agent that verifies your documentation instead of generating it — and can
repair it too.**

Every repo has docs that quietly rot: a renamed CLI flag, a deleted config key, an env
var nobody reads anymore, an install command that no longer works. Plenty of AI tools
*write* docs — Doc-Drift Sentinel is the opposite: it reads the docs you already have,
extracts every objectively checkable claim, and cross-examines each one against your
actual source tree using Claude. Drift gets reported before your users find it — and
with repair mode enabled, fixed by an automatic pull request you just review and merge.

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

With `fix_mode` enabled, drift detection continues into repair:

```
 drift found
      │
      ▼
 ⑤ Fix generation (Claude) — exact old_text → new_text patches per drifted claim
 ⑥ Safe patching (pure Python) — old_text must match EXACTLY ONCE, else rejected
 ⑦ Self-verification (Claude) — every applied fix is re-checked against the code;
     failures are reverted and flagged "needs human"
 ⑧ Delivery — dry_run: patch file artifact · pr: auto pull request for human review
```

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
| `fix_mode` | `off` | `off` (detect only), `dry_run` (patch artifact), or `pr` (auto fix PR) |
| `max_fixes` | `20` | Cap on drifted claims fixed per run |
| `fix_branch` | `docdrift/fixes` | Agent-owned branch used for fix PRs |
| `github_token` | `${{ github.token }}` | Token used for PR comments and fix PRs |

## Outputs

| Output | Description |
|---|---|
| `drift_count` | Number of drifted claims found |
| `report_path` | Path to the generated `docdrift-report.md` |
| `fix_pr_url` | URL of the fix pull request (`fix_mode: pr` only) |
| `fix_patch_path` | Path to the generated patch file (`fix_mode: dry_run` only) |

## Repair mode

Detection alone still needs a human to make the edit — repair mode closes that loop.
Enable it on a scheduled run:

```yaml
permissions:
  contents: write        # push the agent-owned fix branch
  pull-requests: write   # open the fix PR + post comments

jobs:
  audit-and-fix:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: <your-username>/doc-drift-sentinel@v1
        with:
          anthropic_api_key: ${{ secrets.ANTHROPIC_API_KEY }}
          fix_mode: pr
```

**Safety guarantees:**

- **The AI never edits files.** Claude only *proposes* patches as structured data;
  deterministic Python applies them, and only when the target text matches exactly
  once. Anything ambiguous is rejected and reported, never guessed at.
- **Every fix is double-checked.** Applied fixes are re-verified against the code;
  any fix that fails the self-check is reverted and flagged for a human.
- **Human in the loop.** Fixes ship as a pull request on the agent-owned
  `docdrift/fixes` branch — nothing is ever pushed to your default branch.
- **Blast radius is bounded.** Only audited doc files can be touched, at most
  `max_fixes` per run, and repair errors never break the detection report.
- On `pull_request` events, `fix_mode: pr` degrades to `dry_run` (a patch is
  attached to the report instead of opening a PR from a PR). Use `schedule`,
  `push`, or `workflow_dispatch` triggers for automatic fix PRs.
- Start with `fix_mode: dry_run` to see the exact diff the agent *would* ship
  before trusting it with PRs.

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
