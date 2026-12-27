# DevTeam AI Studio · Study!

Start a conversation in a selected local checkout, follow an external session
or explore a fictional replay. The three modes are mutually exclusive.
Codex runs the agents. The standard Python kit still works independently.

## Build and run on Windows

Tested with Node 22.12.0, npm 10.9, Python 3.13 and the independent npm
Codex CLI 0.172.0. Start in the repository root. The first install needs
registry access. Dependencies are local to this folder.

```powershell
Set-Location -LiteralPath .\studio
npm.cmd ci
if ($LASTEXITCODE -ne 0) { throw 'Install failed' }
npm.cmd run build
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
Set-Location ..
python -B studio/server.py --demo
```

Open [the local office](http://127.0.0.1:4317). **Demonstração** uses a
paused fictional replay. Play, rewind or drag the slider. Click a character
or a row to link the two views. The bookshelf opens the full history. The
noticeboard filters tasks and outcomes. Use Ctrl+C to stop the server.

## Send tasks from the browser

After building, use an available port and run this at the Git root in
a normal Windows PowerShell window. Use the trusted checkout, account and
independent npm CLI described in the [setup guide](../README.md#2-start-an-agent-session).

```powershell
python -B studio/server.py --control
```

1. Open the **complete** loopback link printed by the server. Its fragment
   holds a private, random key for this launch. Do not share it or include it
   in screenshots. The page removes it from the address bar and stores it
   in the tab's session storage. An address without the key in a fresh tab
   cannot access the controlled conversation.
2. Confirm **Controle local** and **devteam-ai**. Write a request and click
   **Enviar** or press Ctrl+Enter. For example, ask the Orchestrator to have
   Developer summarize the setup guide and then have QA check it without edits.
   Real requests use your Codex account and may consume quota or change files.
3. In the default checkout the first send starts the main thread. Wait for confirmation from Codex.
   Expand the conversation to read replies. Use **Histórico** for all visible
   events and inspect individual agent cards for results. You can draft the
   next message while a turn runs. Send it after the current turn ends.
4. Review any requests, including the action and scope, before responding.
   The Studio offers only one-time decisions from the supported subset. Some
   commands or file requests with incomplete or masked details allow refusal
   only. Additional permission requests can only be declined. No policy edits,
   session-wide approval, secret questions or MCP interactions are supported.
   Unsupported interactions fail closed. Approving an action never accepts a
   deliverable or authorizes integration.
5. **Solicitar interrupção** targets the current main turn. Check the child
   cards independently. A request can be pending and children may continue
   or have unconfirmed status. Stopping does not revert file changes.

One launch owns one conversation. Refreshing the same tab keeps the link
to the running server. Drafts and an outstanding send ID are kept in tab
session storage until confirmation. Don't enter secrets. After a network
failure the page polls for the outcome and never resubmits automatically.
Check the recorded task before releasing a draft whose receipt is unclear.
If the stdio connection dies, the Studio cannot regain control simply by
reading a thread. Review any remaining work before restarting. Ctrl+C stops
the service. Starting it again creates a new private link and starts with no
controlled thread. Codex itself may retain its session history.

## Open another local project

Keep a running instance and its assets intact by building a separate preview.
With dependencies already installed, run from the DevTeam AI repository root.

```powershell
npm.cmd --prefix studio run build -- --outDir dist-preview
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
python -B studio/server.py --control --preview --port 0
```

Port 0 chooses a free loopback port. Open the **new private link** printed by
that process. Refreshing an older server cannot load this backend. Each server
has its own control key. Avoid two controllers editing the same checkout.

1. Choose **Abrir projeto**. Paste an absolute local directory without quotes
   or select a label from the optional [local catalog](../projects/README.md).
   Studio reads only IDs and paths at startup. It never runs catalog commands,
   scans the disk, registers folders or writes configuration to a target.
2. Choose **Verificar pasta**. Review the resolved Git root, branch or
   detached HEAD, working changes and expected models. A subfolder, link or
   junction can resolve to a different root than expected. The preview
   disables Git filters, ignores dirty submodule contents and does not
   refresh the index. Filtered files such as LFS may appear changed.
3. **Configuração pendente** keeps the previous selection. Review the
   exact checkout and its instructions, Git configuration, hooks and Codex
   settings independently before trusting it. If appropriate, open Codex
   in that root and explicitly trust only that project. Persistent trust
   is a user-level decision for that path and can enable project configuration,
   hooks and rules on later launches. Catalog membership grants no trust.
   Studio requires an exact trusted entry, including for a linked worktree.
   It does not request a sandbox override to establish trust. Inspect again.
4. **Confirmar e abrir** rechecks the preview and opens a fresh thread.
   The old conversation is not migrated or resumed. Check the project bar
   and the path in approval dialogs. Other tabs with stale data must reload.
   Drafts stay in the originating tab under a per-conversation key.
5. Wait for the current turn, requests and all known children to finish.
   An interrupted parent is insufficient. If an active, unreadable or uncertain
   child blocks switching, verify the run in Codex. Do not assume it stopped.
   Only direct children are verified. Evidence of deeper delegation blocks
   switching for that conversation, even after the parent has stopped.

The adapter targets the independent CLI 0.172.0. It uses
[App Server](https://developers.openai.com/codex/app-server/) `config/read`
and `model/list`, then supplies the two existing role files using
[`agents.<name>.config_file`](https://developers.openai.com/codex/config-reference/)
in `thread/start.config` for other checkouts. The normal kit uses its native
project definitions. Destination instructions remain in place. Conflicting
role files, unavailable models or incompatible policies require review.
The displayed child models are configuration expectations. A successful
start alone does not prove a child has run.

Before accepting a turn Studio checks the returned root, runtime workspace
roots, parent model, delegation mode, human on-request approvals and the
workspace-write policy. It requires no extra writable roots, network access
off and both temporary-directory exceptions excluded. Checks describe the
runtime policy, not an OS-level isolation audit. Reading outside the checkout
may still be possible. Review any one-time approvals carefully. Local paths
and Git file names are intentionally visible to the authenticated browser.
Do not publish screenshots, launch links or local evidence.

## Observe an external session (read-only)

Use the [existing workflow](../README.md#2-start-an-agent-session) in this
trusted Git root, with the same Codex account and home. Choose a non-ephemeral
main thread whose messages you are comfortable displaying. **Demonstração**
shows a fictional replay. To inspect a completed run, use its main thread UUID
in the Studio window below. To observe an ongoing session, use both windows.

**Window 1 — Codex.** Open PowerShell at the repository root and start the
standalone CLI.

```powershell
codex.cmd --strict-config
```

Enter `/status` in the main Codex TUI and copy the UUID from the `Session`
field. This is the `thread.id` in App Server's `thread/start` response.
Do not use the ID of a turn, a child or a Work chat. In this checkout,
`/status` showed `Session` before the first prompt, but `thread/read`
returned `thread not loaded` at that point.

Send a first planning request that names your task and explicitly holds
delegation. A suitable request is

> Assess the missing two-window instructions in the Studio guide and give
> short acceptance criteria. Do not edit files or delegate. Wait for my
> next request.

Wait for the reply and leave this same Codex session open.

**Window 2 — Studio.** Use a second PowerShell window at the same root. If
the demo server is running, stop it with Ctrl+C in its window first. Run
the following and paste the main session UUID at the prompt.

```powershell
where.exe codex
codex.cmd --version
$threadId = Read-Host 'Main Codex thread UUID'
python -B studio/server.py --thread $threadId
```

Open [the local office](http://127.0.0.1:4317). Reload the page after switching
modes or sessions. For an ongoing run, verify **Sessão real**, the planning
request and reply in **Histórico**, and **Ainda não acionado** on both
specialists before delegating. Return to the same Codex TUI in window 1
and explicitly authorize the Developer. Wait for the Developer to finish.
If the Developer returned a draft for manual application, review and apply it before authorizing QA
in window 1 to review the change.

Studio polls the selected session as work proceeds. A card may show
**Estado não confirmado** before the recorded turn ends. When work finishes,
**Sessão real** continues to identify the source of the recorded history.
Active work and completed runs share this label. Use Ctrl+C in window 2
to stop the Studio server. Execution and approval decisions stay in window 1.

The adapter reuses the CLI found by `shutil.which("codex")`. It neither
attaches to an arbitrary terminal nor enumerates local sessions. It observes
only the UUID you supply and never selects another session automatically.
A missing CLI, mismatched checkout, unreadable thread or invalid child link
can make a snapshot unavailable. Check the selected UUID, checkout, CLI and
account. The page retries and labels the last successful snapshot as stale.
There is no fallback to demo.

## Transport and limits

The tested channel is the experimental App Server over stdio. The observer
uses `initialize`, `initialized` and `thread/read` with `includeTurns`.
The browser polls about 2.5 seconds after each reply in observation mode
and one second after each reply in control mode.
This is polling of recorded data. Transient activity can be delayed or
absent. **Atualização pendente** in control mode means the Studio is showing
the last confirmed snapshot while it checks the same conversation. Sending
another task and opening a different project are blocked during that delay.
The Studio never resends the message on its own. **Sem conexão** indicates
that the browser or the App Server transport was lost. A second process can see `notLoaded` and an unfinished turn marked
`interrupted` with no completion time. Studio marks this as unconfirmed.
A confirmed terminal state and a FAIL verdict are independent.

Only direct Developer and QA children at this checkout are supported.
Names and roles come from thread metadata. The latest session per role
appears on its card. Earlier public events remain in history. There is no
inference of missing prompts, plans or verdicts. QA badges require a leading
PASS, FAIL or BLOCKED in the final answer. Per-agent tokens, private reasoning,
command contents and tool outputs are not displayed. Times use the browser's
local clock zone. Turn times only have second precision.

History preserves each session's recorded order. A recorded delegation
sets the earliest position for an untimed child turn. A child completion or
interruption recorded by the parent joins the corresponding child turn
before the parent's next action. When timestamps are missing, the history
warns that the exact order across sessions is uncertain. Missing times
stay blank or appear as unavailable. Action events carry the operation's
`status` when recognized, independently of turn status. Only completed
send calls show a confirmed handoff to a verified recipient.

The adapter only binds to 127.0.0.1. It verifies Host and Origin and serves
built assets and `GET /api/state`. Only control accepts `POST /api/control` and `POST /api/project`
with the launch key, same-origin checks and structured JSON. It uses aliases for identifiers and masks
common credentials (including AWS access keys) and local paths. Restricted
answers and unknown moderation display modes are omitted before extracting
messages or verdicts. Text filtering is heuristic. Keep secrets
out of prompts and replies, use a trusted local machine and never forward the
port. Other processes on this machine can read the selected public messages.
Keep real evidence under the ignored `evaluations/runs/` directory.

## Checks

From the repository root, after installing the local dependencies, run

```powershell
python -B scripts/validate.py
python -B -m unittest discover -s tests -v
python -B -m unittest discover -s studio -v
Set-Location -LiteralPath .\studio
npm.cmd test
npm.cmd run build
Set-Location ..
```

For an integration check, explicitly select a recorded [E01](../evaluations/scenarios.md)
run. Compare the parent and two child replies against Codex. Check that
clicking each card highlights its character, selecting a character opens its
details and stopping the server leaves a visible connection warning.
