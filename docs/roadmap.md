# Roadmap

## v0.1 · Delivered

The [workflow](../workflows/implement-feature.md) coordinates Developer and
QA in one checkout under a human operator. The kit includes native Codex
configuration, role-specific model selection, a manual registry, catalog
preflight and offline validation. [Evaluation scenarios](../evaluations/scenarios.md)
separate reported agent runs from reproducible regression tests.

## Studio · Local preview

[DevTeam AI Studio](../studio/README.md) controls one conversation it creates
or observes an external session. A separate demo exercises the interface offline.
Coverage across CLI versions and transports remains to be evaluated.

## v0.2 · Planned

| Area | Status | Proposed outcome |
| --- | --- | --- |
| Multi-project support | Planned | Select an authorized local repository and verify its Git root before work begins. |
| Project context | Planned | Load the selected project's conventions, constraints and test instructions without mixing repositories. |
| Persistent memory | Planned | Investigate local storage for decisions, history and working context. Test project separation, retention and deletion. |
| GitHub integration | Planned | Use Issues to manage the backlog, acceptance criteria and task progress. |
| Evaluation and observability | Planned | Record role execution, checks and outcomes consistently so comparable runs and failures can be reviewed. |
| Security and isolation | Planned | Narrow permissions by role and test that out-of-scope writes are blocked. |

## Beyond v0.2

A custom MCP server remains a proposal. Evaluate a dedicated orchestrator
or additional roles only after comparing single-agent and team
runs on equivalent tasks. Document negative results as well as gains.

**Licensing decision pending.**
