# DevTeam AI

A local-first, multi-agent workflow for Codex CLI. Give the main session a task
and acceptance criteria. A Developer implements the change, QA independently
checks it, and you decide whether to accept the diff.

The goal is to make AI-assisted changes reviewable in Git. Edits and tests
run locally. Codex may send context to cloud models and consume account
quota. The core kit runs without a separate server. An optional
[DevTeam AI Studio](studio/README.md) lets you [open a local checkout](studio/README.md#open-another-local-project), start a task, continue the
conversation and review supported Codex requests in a local pixel-art office.
You can also observe an external session in read-only mode or play a demo.

For example, the E02 fix makes the validator report the file path, line and
column when it encounters malformed registry JSON.

## Architecture

```mermaid
flowchart TD
    H[Human operator] -->|Goal and acceptance criteria| O[Orchestrator in Codex CLI]
    O --> D[Developer]
    D --> I[Implementation and tests]
    I -->|Diff and evidence| O
    O -->|After implementation| Q[QA]
    Q --> V[Independent review and validation]
    V -->|Verdict and findings| O
    O -->|Diff, results and risks| A[Human approval]
```

## Features in v0.1

The kit includes [role instructions](AGENTS.md), per-agent model
settings, a [Git workflow](workflows/implement-feature.md), a manual
[project registry](projects/README.md) and offline checks. The main session
coordinates one writer at a time. See [architecture](docs/architecture.md)
and [security](docs/security.md) for permission limits and review rules.
To adopt the workflow elsewhere, follow [Using another repository](docs/architecture.md#using-another-repository).

## Getting started on Windows

### 1. Check the kit offline

Use PowerShell, Git and Python 3.11+ with a writable temporary directory.
The checks use only the Python standard library. For a fresh clone, run the
whole block from the parent directory. If you already have a checkout, skip
cloning and run the two Python checks from the repository root.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    if (Test-Path -LiteralPath './devteam-ai') {
        throw 'Destination devteam-ai already exists. Choose another parent directory.'
    }
    git clone https://github.com/DouglasRodriguesBoeno/devteam-ai.git ./devteam-ai
    if ($LASTEXITCODE -ne 0) { throw 'Clone failed.' }
    Set-Location -LiteralPath './devteam-ai' -ErrorAction Stop

    python -B scripts/validate.py
    if ($LASTEXITCODE -ne 0) { throw 'Validation failed.' }
    python -B -m unittest discover -s tests -v
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed.' }
}
```

The validator checks required files, TOML, the example registry and local
Markdown links. The suite tests model selection and registry diagnostics.
One of eight tests covers the Windows npm launcher and skips on other platforms.

### 2. Start an agent session

Use a [compatible Codex CLI](docs/compatibility.md) with custom agents and an
account with model access. If needed, install it with `npm install -g @openai/codex`
(requires Node.js, npm and network access). Run `codex --version` and, if signed
out, `codex login`. Keep credentials outside the repository.

Review the [settings](.codex/config.toml), [Developer](.codex/agents/developer.toml)
and [QA](.codex/agents/qa.toml) files before trusting this checkout in Codex.
Codex may ignore settings in untrusted projects. From the repository root,
check the catalog and launch on success.

```powershell
python -B scripts/check_models.py
if ($LASTEXITCODE -eq 0) {
    codex --strict-config -s workspace-write -a on-request
}
```

The project requests `gpt-6.2-astra`. To select another listed model, add the
same `--model <slug>` to both commands. Each role can override inheritance with
`model` in its TOML. [Model selection](docs/models.md) explains precedence.
Catalog visibility does not guarantee access at runtime.

## Validation

| Experiment | Evidence |
| --- | --- |
| E01 · Delegation | The maintainer reports successful Developer and QA delegation. No passing transcript is tracked. The earlier [TASK-004 attempt](docs/task004-validation.md) was **BLOCKED**. |
| E02 · Registry diagnostics | The maintainer verified a run with implementation, independent QA and eight passing tests. The [regression tests](tests/test_validate.py) reproduce the validator behavior separately. |

Start with the [E01 prompt and E02 replay](evaluations/scenarios.md).
Offline tests cannot establish which agents ran. The [bootstrap report](docs/validation.md)
records the initial checks before either experiment.

## Roadmap

**Planned for v0.2** — multi-project support, project context, persistent
memory research, GitHub Issues integration, evaluation and observability,
and stronger isolation. See the [roadmap](docs/roadmap.md). Licensing is pending.
