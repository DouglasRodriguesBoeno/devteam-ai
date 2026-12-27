# Architecture · v0.1

Codex CLI runs the agents. The kit supplies native TOML configuration and a
[workflow](../workflows/implement-feature.md) that the main session follows
through instructions. There is no separate scheduler or state machine.

## Roles and handoffs

| Role | Responsibility |
| --- | --- |
| Human operator | Choose the repository, goal and acceptance criteria. Review the proposed changes and decide whether to integrate them. |
| [Orchestrator](../AGENTS.md) | Run in the main session. Verify the Git root, branch, base SHA and local changes. Assign files and review proposed commands. |
| [Developer](../.codex/agents/developer.toml) | Implement the scoped change and relevant tests. Return changed files, commands, exit codes and limitations. |
| [QA](../.codex/agents/qa.toml) | Independently inspect the diff and new files, run reviewed local checks and report PASS, FAIL or BLOCKED per criterion. |

The Orchestrator gives Developer the absolute checkout path, branch, base and
task scope. Once edits stop, QA receives the same checkout, base, criteria,
diff and Developer evidence. Although the configuration permits two concurrent
agent threads, the workflow keeps implementation and review sequential.

On FAIL, the Orchestrator sends findings back to Developer and repeats QA,
with at most two correction rounds. If a required check is blocked or the
limit is reached, report the remaining issues. Return the diff, test results
and risks for human review. Command approval never authorizes integration.

## Configuration and checks

- [Project TOML](../.codex/config.toml) requests `workspace-write` and
  `on-request`. QA follows instructions to leave sources, tests and settings
  unchanged. It shares the parent's permissions and tests can create files.
  See [security guidance](security.md).
- Both role files omit an active `model` key. They inherit the parent model
  unless another default or override applies. Set a top-level `model` in a
  role file for an explicit choice. [Model preflight](../scripts/check_models.py)
  checks selections against `codex debug models` without invoking inference
  or substituting models. See [scope and limitations](models.md).
- The [offline validator](../scripts/validate.py) checks the kit's file and
  configuration contracts. It never runs registry commands. The
  [model tests](../tests/test_models.py) and [registry tests](../tests/test_validate.py)
  run separately from live agent evaluations.

## Optional Studio adapter

The [Studio](../studio/README.md) is a separate local build. A Python adapter
serves the compiled React application and a session snapshot on loopback.
It launches the existing CLI through the system path, exchanges JSON over
stdio and reads only the selected root and children linked by
`subAgentActivity.agentThreadId`. It checks the checkout, parent and role
before projecting public fields. Observation and demo modes reject control
actions.

In control mode a per-launch key protects snapshots, actions and project
selection. The adapter serializes selection with actions. A preview ticket
binds one inspected path, canonical Git state, expected models and current
conversation. Confirmation rechecks the destination and the current agents,
then validates a new Codex thread before retiring the previous controller.
Each send, interrupt or approval must name the current run. Drafts and
request IDs are scoped to the run. Only an already trusted root is eligible.
The [project guide](../studio/README.md#open-another-local-project) covers
roles, permissions and conservative switching limits.

The controller owns the thread returned by `thread/start`. Subsequent
`turn/start` calls send just the new message and a client ID. A version guard
serializes actions. The adapter correlates replies and server requests by ID,
expires pending requests, and targets `turn/interrupt` at the main turn.
It reads the same thread to reconcile a lost response. The browser never
chooses a target thread, RPC method or permissions. After a broken stdio
connection the controller cannot issue new turns on that thread.

The browser derives the room, speech bubbles, activity panel and history from
one typed event list. Stable event IDs prevent duplicates. Execution state
comes from turns. A QA verdict comes from an explicit prefix in its reply.
Disconnects leave a marked, stale snapshot. Demo data requires a separate
startup mode. Git and Codex remain responsible for changes and approvals.

## Using another repository

Each session targets one authorized checkout. The [manual registry](../projects/README.md)
lists paths and suggested commands. A registry entry grants no access.

1. Verify the target's Git root, instructions and working tree. Record the base
   and use a task branch or separate worktree. Worktrees share Git metadata
   and do not carry uncommitted edits from the original checkout.
2. Review and merge compatible project settings and Orchestrator instructions
   manually. Add both role files and the workflow without overwriting existing
   files. Adjust references and review adoption separately from feature work.
3. Start `codex --strict-config -C "<target-path>" -s workspace-write -a on-request`.
   Verify trust, permissions and role availability there. Changing directories
   alone does not install the kit.

The kit has no automatic project selection, persistent memory service or
custom MCP server. Versioned documents preserve decisions. Private run reports
under `evaluations/runs/` are ignored by Git.
