"""One local Studio conversation. Only the creating stdio connection can act."""

import json
import logging
import re
import shutil
import subprocess
from concurrent.futures import Future
from copy import deepcopy
from pathlib import Path
from threading import Lock, Thread
from time import monotonic
from uuid import UUID, uuid4

if __package__:
    from .server import Observer, REPO, TIMEOUT, alias, public, snapshot
else:
    from server import Observer, REPO, TIMEOUT, alias, public, snapshot


class Rejected(Exception):
    """An explicit RPC error, distinct from losing the reply."""


REFRESH_TIMEOUT = 1
RPC_LOG = logging.getLogger("studio.rpc")
SNAPSHOT_ERRORS = (Rejected, TimeoutError, ValueError, KeyError, TypeError, AttributeError, RecursionError)
REFRESH_NOTICE = "Não foi possível atualizar a conversa. Último estado conhecido."


class Client(Observer):
    """Route replies by connection-local ID. Server requests have their own ID space."""

    def __init__(self, dispatch):
        super().__init__(None)
        self.dispatch = dispatch
        self.pending = {}
        self.reads = {}
        self.dead = False
        self.writer = Lock()

    def connect(self, deadline=None):
        codex = shutil.which("codex")
        if not codex:
            raise FileNotFoundError
        self.process = subprocess.Popen(
            [codex, "app-server", "--listen", "stdio://"], cwd=REPO,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        Thread(target=self.receive, args=(self.process.stdout,), daemon=True).start()
        self.call("initialize", {
            "clientInfo": {"name": "devteam_studio", "version": "0.1.0"},
            "capabilities": {"experimentalApi": True, "requiredHumanApproval": True},
        }, deadline=deadline)
        self.write({"method": "initialized", "params": {}})

    def receive(self, stream):
        outcome = "eof"
        try:
            with stream:
                for line in stream:
                    try:
                        message = json.loads(line)
                        if not isinstance(message, dict):
                            continue
                        if "method" in message:
                            self.dispatch(self, message)
                        elif type(message.get("id")) is int:
                            with self.lock:
                                future = self.pending.pop(message["id"], None)
                                if future is not None:
                                    future.set_result((message, monotonic()))
                    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                        RPC_LOG.debug("invalid-message")
        except OSError:
            outcome = "transport-error"
        finally:
            if self._disconnect():
                RPC_LOG.debug("%s", outcome)

    def _disconnect(self):
        with self.lock:
            if self.dead:
                return False
            self.dead = True
            for future in self.pending.values():
                future.set_exception(ConnectionError())
            self.pending.clear()
            return True

    def write(self, message):
        with self.writer:
            if self.dead or not self.process:
                raise ConnectionError
            try:
                self.process.stdin.write(json.dumps(message).encode() + b"\n")
                self.process.stdin.flush()
            except (ValueError, OSError):
                if self._disconnect():
                    RPC_LOG.debug("write-error")
                raise ConnectionError from None

    def _request(self, method, params):
        with self.lock:
            if self.dead:
                raise ConnectionError
            self.sequence += 1
            rpc = self.sequence
            future = self.pending[rpc] = Future()
        started = monotonic()
        self.write({"method": method, "params": params, "id": rpc})
        return rpc, future, started

    def _reply(self, method, request, deadline):
        rpc, future, started = request
        try:
            reply, received = future.result(timeout=max(0, deadline - monotonic()))
        except TimeoutError:
            RPC_LOG.debug("%s id=%d timeout elapsed=%.3fs", method, rpc, monotonic() - started)
            raise
        except ConnectionError:
            RPC_LOG.debug("%s id=%d closed elapsed=%.3fs", method, rpc, monotonic() - started)
            raise
        RPC_LOG.debug("%s id=%d %s elapsed=%.3fs", method, rpc,
                      "error" if "error" in reply else "reply", received - started)
        if "error" in reply:
            raise Rejected
        if not isinstance(reply.get("result"), dict):
            raise ValueError
        return reply["result"]

    def call(self, method, params, *, deadline=None):
        deadline = monotonic() + TIMEOUT if deadline is None else deadline
        request = self._request(method, params)
        try:
            return self._reply(method, request, deadline)
        finally:
            with self.lock:
                self.pending.pop(request[0], None)

    def read(self, thread_id, *, deadline):
        method = "thread/read"
        if self.dead:
            raise ConnectionError
        if monotonic() >= deadline:
            raise TimeoutError
        # A poll deadline bounds waiting in HTTP. Reuse the stdio read until it replies.
        if thread_id not in self.reads:
            self.reads[thread_id] = self._request(method, {"threadId": thread_id, "includeTurns": True})
        try:
            result = self._reply(method, self.reads[thread_id], deadline)["thread"]
        except TimeoutError:
            raise
        except Exception:
            del self.reads[thread_id]
            raise
        del self.reads[thread_id]
        return result

    def close(self):
        with self.writer:
            self._disconnect()
            super().close()


METHODS = {
    "item/commandExecution/requestApproval": "command",
    "item/fileChange/requestApproval": "file",
    "item/permissions/requestApproval": "permissions",
    "item/tool/requestUserInput": "question",
}
TERMINAL = ("completed", "failed", "interrupted")
TOKENS = ("inputTokens", "cachedInputTokens", "outputTokens", "totalTokens")


def string(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError
    return value


def location(path, repo=REPO):
    if not path:
        return "não informado"
    path = Path(path)
    if path.is_absolute():
        if not path.is_relative_to(repo):
            return "fora do projeto […]"
        path = path.relative_to(repo)
    return public(str(path)) if ".." not in path.parts else "[…]"


def files(changes, repo=REPO):
    lines = []
    for change in changes:
        kind = change["kind"]
        line = kind["type"] + " " + location(change["path"], repo)
        if kind.get("move_path"):
            line += " → " + location(kind["move_path"], repo)
        lines.append(line)
    return "\n".join(lines)


def permissions(profile, repo=REPO):
    parts = []
    if (profile.get("network") or {}).get("enabled"):
        parts.append("rede")
    fs = profile.get("fileSystem") or {}
    for mode in ("read", "write"):
        for path in fs.get(mode) or []:
            parts.append(mode + " " + location(path, repo))
    for entry in fs.get("entries") or []:
        path = entry["path"]
        target = location(path.get("path"), repo) if path["type"] == "path" else path["type"]
        parts.append(entry["access"] + " " + target)
    return ", ".join(parts) or "alcance não informado"


def questions(params):
    result, keys = [], {}
    for q in params["questions"]:
        key = string(q["id"])
        if key in keys.values() or q.get("isSecret", False) is not False:
            raise ValueError
        token = alias(key)
        keys[token] = key
        question = dict(id=token, header=public(q["header"]), question=public(string(q["question"])),
                        isOther=q.get("isOther", False) is True)
        options = []
        for option in q.get("options") or []:
            label = string(option["label"])
            if public(label) != label or any(o["label"] == label for o in options):
                raise ValueError
            options.append(dict(label=label, description=public(option["description"])))
        if options:
            question["options"] = options
        result.append(question)
    if not result:
        raise ValueError
    return result, keys


def public_command(text):
    # A standard Windows launcher is not a personal path. Keep the complete
    # executable visible and still mask the arguments and all other paths.
    if not text:
        return None
    prefix = re.match(
        r'(?i)^"C:\\(?:Windows\\System32\\(?:WindowsPowerShell\\v1\.0\\powershell|cmd)'
        r'|Program Files\\PowerShell\\7\\pwsh)\.exe"(?=\s)', text)
    if prefix:
        return prefix[0] + public(text[prefix.end():])
    return public(text)


def prompt(kind, params, changes, repo=REPO):
    item = dict(id=uuid4().hex, kind=kind, decisions=[])
    if kind == "question":
        item["context"] = ("Resposta necessária" if params.get("isBlocking", True)
                           else "Pergunta não bloqueante")
        item["questions"], keys = questions(params)
        return item, keys

    choices = ["accept", "decline", "cancel"]
    if kind == "permissions":
        context = ["Permissões adicionais (somente recusa)", permissions(params["permissions"], repo),
                   "Diretório do projeto: " + location(params.get("cwd"), repo)]
        choices = ["decline"]
    elif kind == "file":
        context = ["Alteração de arquivos", changes or "Arquivos não informados"]
        if params.get("grantRoot") is not None:
            context.append("Escrita pela sessão: " + location(params["grantRoot"], repo))
            choices.remove("accept")
        else:
            context.append("Apenas esta alteração")
            if not changes or "[…]" in changes:
                choices.remove("accept")
    else:
        action = {"command": "Comando", "writeStdin": "Entrada de terminal",
                  "humanCommand": "Comando com aprovação humana"}[params.get("kind", "command")]
        command = public_command(params.get("command"))
        context = [action + " (uma vez)", command or "Comando não informado",
                   "Diretório do projeto: " + location(params.get("cwd"), repo)]
        network = params.get("networkApprovalContext")
        if network:
            context.append("Rede: " + network["protocol"] + " " + public(network["host"]))
        if params.get("additionalPermissions") is not None:
            context.append("Permissões adicionais: " + permissions(params["additionalPermissions"], repo))
            choices.remove("accept")
        elif not (command or network) or any("[…]" in s for s in context):
            choices.remove("accept")
        available = params.get("availableDecisions")
        if available is not None:
            if not isinstance(available, list):
                raise ValueError
            choices = [c for c in choices if c in available]
    if not choices:
        raise ValueError
    if params.get("reason"):
        context.append(public(params["reason"]))
    item.update(context="\n".join(context), decisions=choices)
    return item, {}


def response(item, keys, body):
    if item["kind"] != "question":
        if set(body) != {"action", "id", "decision"} or body["decision"] not in item["decisions"]:
            raise ValueError
        if item["kind"] == "permissions":
            return {"permissions": {}, "scope": "turn"}
        return {"decision": body["decision"]}
    answers = body.get("answers")
    if (set(body) != {"action", "id", "answers"} or not isinstance(answers, dict)
            or answers.keys() != keys.keys()):
        raise ValueError
    result = {}
    for q in item["questions"]:
        answer = string(answers[q["id"]])
        if q.get("options") and not q["isOther"] and not any(
                answer == o["label"] for o in q["options"]):
            raise ValueError
        result[keys[q["id"]]] = {"answers": [answer]}
    return {"answers": result}


class Controller:
    def __init__(self, repo=REPO):
        self.repo = repo
        self.children = set()
        self.spawn_parents = set()
        self.switch_uncertain = False
        # Never wait for an RPC under the lock used by the reader.
        self.operation = Lock()
        self.lock = Lock()
        self.client = self.root = None
        self.closed = self.detached = False
        self.run_id = alias(uuid4().hex)
        self.revision = 0
        self.incomplete = False
        self.phase = "ready"
        self.confirmed = self.unconfirmed = self.turn = None
        self.seen = set()
        self.events = []
        self.roles = {}
        self.active = {}
        self.child_starts = {}
        self.ended = {}
        self.completed_items = set()
        self.requests = {}
        self.changes = {}
        self.usage = {}
        self.notice = None
        self.refresh_notice = None

    @property
    def version(self):
        return alias(self.run_id, self.revision, self.phase, bool(self.active), self.incomplete,
                     bool(self.refresh_notice), self.child_start_pending)

    @property
    def child_start_pending(self):
        return not self.roles.keys().isdisjoint(self.child_starts)

    def _expire(self, key):
        for token, (_, target, _, _) in list(self.requests.items()):
            if target[:len(key)] == key:
                del self.requests[token]
        for target in list(self.changes):
            if target[:len(key)] == key:
                del self.changes[target]

    def _dispatch(self, client, message):
        reply = None
        with self.lock:
            if self.closed or self.client is not client:
                return
            method = message["method"]
            p = message.get("params") or {}
            thread = p.get("threadId")
            if "id" in message:
                rpc = message["id"]
                if type(rpc) not in (str, int):
                    raise ValueError
                try:
                    kind = METHODS[method]
                    key = (string(thread), string(p["turnId"]), string(p["itemId"]))
                    for token, previous in list(self.requests.items()):
                        if previous[0] == rpc:
                            del self.requests[token]
                            raise ValueError
                    if (self.detached or not self.root or key[:2] in self.ended
                            or key in self.completed_items):
                        raise ValueError
                    item, keys = prompt(kind, p, self.changes.get(key), self.repo)
                    # A child request may precede the next snapshot. Keep it private
                    # until both its relationship and active turn have been verified.
                    self.requests[item["id"]] = (rpc, key, item, keys)
                except (KeyError, TypeError, ValueError, AttributeError):
                    reply = {"id": rpc, "error": {"code": -32601, "message": "Unsupported request"}}
                    self.notice = "O Studio recusou uma solicitação incompatível."
            elif method == "serverRequest/resolved":
                for token, (rpc, key, _, _) in list(self.requests.items()):
                    if key[0] == thread and rpc == p["requestId"]:
                        del self.requests[token]
            elif method == "thread/started":
                child = p["thread"]
                parent = child.get("parentThreadId")
                if parent and parent == self.root:
                    self.children.add(child["id"])
                elif parent:
                    # A notification can precede discovery of its direct parent.
                    self.spawn_parents.add(parent)
                    if parent in self.children:
                        self.switch_uncertain = True
            elif method == "turn/started":
                if self.root and not self.detached and thread != self.root:
                    thread, turn = string(thread), string(p["turn"]["id"])
                    if (thread, turn) not in self.ended:
                        # Ownership is established by snapshot, before this
                        # notification can affect the view or control.
                        self.child_starts[thread] = turn
            elif method == "turn/completed":
                turn = p["turn"]
                if turn["status"] in TERMINAL:
                    self._finish(thread, turn["id"], turn["status"])
            elif method == "item/completed":
                self._finish_item((thread, p["turnId"], p["item"]["id"]))
            elif method == "item/started" and p["item"]["type"] == "fileChange":
                self.changes[thread, p["turnId"], p["item"]["id"]] = files(p["item"]["changes"], self.repo)
            elif method == "item/fileChange/patchUpdated":
                key = (thread, p["turnId"], p["itemId"])
                self._expire(key)  # an earlier approval would describe a different patch
                self.changes[key] = files(p["changes"], self.repo)
            elif method == "thread/tokenUsage/updated":
                total = p["tokenUsage"]["total"]
                if all(type(total.get(k)) is int and total[k] >= 0 for k in TOKENS):
                    self.usage[thread] = {k: total[k] for k in TOKENS}
        if reply is not None:
            client.write(reply)

    def _finish_item(self, key):
        self.completed_items.add(key)
        self._expire(key)

    def _finish(self, thread, turn, status):
        self.ended[thread, turn] = status
        self._expire((thread, turn))
        if self.active.get(thread) == turn:
            del self.active[thread]
        if thread == self.root and turn == self.turn and not self.unconfirmed:
            self.phase = status

    def _expire_snapshot_items(self, thread, turn):
        for item in turn["items"]:
            if item.get("status") in (*TERMINAL, "declined"):
                self._finish_item((thread, turn["id"], item["id"]))

    def _connect(self, deadline=None):
        if self.client and not self.client.dead:
            return
        if self.client:
            with self.lock:
                self.detached = bool(self.root)
                self.requests.clear()
                self.active.clear()
                self.child_starts.clear()
            self.client.close()
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError
        self.client = Client(self._dispatch)
        try:
            self.client.connect(deadline)
        except Exception:
            self.client.close()
            raise

    def _refresh(self, deadline):
        if not self.root or not (self.turn or self.unconfirmed):
            return
        self._connect(deadline)  # after EOF a new connection is strictly read-only
        client = self.client
        threads = {}

        def read(thread):
            threads[thread] = client.read(thread, deadline=deadline)
            return threads[thread]

        try:
            root = read(self.root)
        except Rejected:
            # The first confirmed turn may not be readable immediately. Retry
            # only the read, never thread/start, turn/start or an answer.
            if self.events or not self.turn:
                raise
            root = read(self.root)
        attempted_child = False

        def read_snapshot(thread):
            nonlocal attempted_child
            if thread == self.root:
                return root
            attempted_child = True
            return read(thread)

        try:
            events = snapshot(self.root, read_snapshot, self.repo)["events"]
        except SNAPSHOT_ERRORS:
            if not attempted_child:
                raise
            # The root identity was checked before reading any child. Apply
            # verified expirations even though the view remains stale.
            with self.lock:
                if root["turns"] and root["turns"][-1]["id"] == self.active.get(self.root):
                    last = root["turns"][-1]
                    self._expire_snapshot_items(self.root, last)
                    if (last["status"] in TERMINAL
                            and (root.get("status", {}).get("type") != "notLoaded"
                                 or last.get("completedAt") is not None)):
                        self._finish(self.root, last["id"], last["status"])
            return "Não foi possível atualizar a atividade dos agentes filhos."
        with self.lock:
            if client.dead:
                raise ConnectionError
            settled_starts = []
            for key, thread in threads.items():
                started = self.child_starts.get(key)
                if started is not None:
                    turn = next((t for t in thread["turns"] if t["id"] == started), None)
                    if turn is None:
                        # The history precedes a turn/started on this verified
                        # child. Keep the prior view and the activity fence.
                        return REFRESH_NOTICE
                    if (turn["status"] in TERMINAL
                            and (thread.get("status", {}).get("type") != "notLoaded"
                                 or turn.get("completedAt") is not None)):
                        settled_starts.append(key)
                if thread["turns"]:
                    last = thread["turns"][-1]
                    if self.ended.get((key, last["id"]), last["status"]) != last["status"]:
                        return REFRESH_NOTICE
            for key in settled_starts:
                del self.child_starts[key]
            self.children.update(set(threads) - {self.root})
            # A collaboration call can reach the log before subAgentActivity.
            # A receiver alone is not authority to read that thread.
            self.switch_uncertain = False
            for turn in root["turns"]:
                for item in turn["items"]:
                    if item["type"] == "collabAgentToolCall" and item.get("tool") in (
                            "spawnAgent", "sendInput", "sendMessage", "followupTask", "resumeAgent"):
                        targets = item.get("receiverThreadIds") or []
                        self.children.update(targets)
                        if item.get("status") == "inProgress":
                            self.switch_uncertain = True
                    if item["type"] == "subAgentActivity" and not item.get("agentThreadId"):
                        self.switch_uncertain = True
            self.incomplete = not self.children.issubset(threads)
            self.events = events
            self.roles = {key: t.get("agentRole") or "orchestrator" for key, t in threads.items()}
            self.active.clear()
            for key, thread in threads.items():
                turns = thread["turns"]
                if not turns:
                    if key != self.root:
                        self.incomplete = True
                    continue
                last = turns[-1]
                if key != self.root:
                    # Only direct children can be verified. An idle child cannot
                    # establish that an agent it spawned has also stopped.
                    if any(item["type"] == "subAgentActivity" or (
                            item["type"] == "collabAgentToolCall" and item.get("tool") == "spawnAgent")
                           for turn in turns for item in turn["items"]):
                        self.spawn_parents.add(key)
                    runtime = thread.get("status", {}).get("type")
                    if runtime not in ("idle", "notLoaded"):
                        self.switch_uncertain = True
                    if (last["status"] not in (*TERMINAL, "inProgress")
                            or runtime == "systemError"
                            or (runtime == "active" and last["status"] in TERMINAL)
                            or any(t["status"] not in TERMINAL for t in turns[:-1])):
                        self.incomplete = True
                self._expire_snapshot_items(key, last)
                # An unloaded thread can reconstruct an open turn as interrupted.
                if thread.get("status", {}).get("type") == "notLoaded" and last.get("completedAt") is None:
                    self.incomplete = True
                    continue
                if last["status"] == "inProgress" and (key, last["id"]) not in self.ended:
                    self.active[key] = last["id"]
                elif last["status"] in TERMINAL:
                    self._finish(key, last["id"], last["status"])
            if not self.children.isdisjoint(self.spawn_parents):
                self.switch_uncertain = True
            turns = root["turns"]
            if self.unconfirmed:
                matches = [t["id"] for t in turns for i in t["items"]
                           if i["type"] == "userMessage" and i.get("clientId") == self.unconfirmed]
                if len(matches) != 1 or matches[0] == self.turn or matches[0] != turns[-1]["id"]:
                    self.phase = "uncertain"
                    return
                self._confirm(matches[0])
                self.notice = None
            if (not turns or turns[-1]["id"] != self.turn
                    or any(t["status"] == "inProgress" for t in turns[:-1])):
                self.phase = "uncertain"
                return
            status = self.ended.get((self.root, self.turn), turns[-1]["status"])
            runtime = root.get("status", {}).get("type")
            if runtime != "idle":
                self.switch_uncertain = True
            if runtime in ("notLoaded", "systemError") or (runtime == "active" and status in TERMINAL):
                self.phase = "uncertain"
            elif status in TERMINAL:
                self.phase = status
            elif status == "inProgress":
                if self.phase != "stopping":
                    self.phase = "running"
            else:
                self.phase = "uncertain"

    def _try_refresh(self):
        try:
            notice = self._refresh(monotonic() + min(REFRESH_TIMEOUT, TIMEOUT))
        except (*SNAPSHOT_ERRORS, OSError):
            notice = REFRESH_NOTICE
        with self.lock:
            self.refresh_notice = notice

    def _confirm(self, turn):
        self.turn = string(turn)
        self.confirmed, self.unconfirmed = self.unconfirmed, None
        self.phase = self.ended.get((self.root, self.turn), "running")
        if self.phase == "running":
            self.active[self.root] = turn

    def _allowed(self, key):
        thread, turn, _ = key
        return (thread in self.roles and self.active.get(thread) == turn
                and (thread != self.root or (turn == self.turn and self.phase == "running")))

    def _state(self, busy=False):
        phase, notice = self.phase, self.notice
        stale = busy or self.refresh_notice is not None
        pending = [dict(deepcopy(item), role=self.roles[key[0]])
                   for _, key, item, _ in self.requests.values() if self._allowed(key)]
        if self.closed or self.detached or (self.client and self.client.dead):
            phase = "uncertain" if self.unconfirmed else "disconnected"
            notice = "Conexão perdida. O controle desta conversa está desativado."
            pending = []
        elif phase == "running" and pending:
            phase = "waiting"
        elif self.incomplete:
            notice = "Não foi possível confirmar o estado dos agentes filhos."
        elif phase in TERMINAL and self.active:
            notice = "Ainda há atividade de agente filho. Aguarde a conclusão antes de enviar."
        if phase == "uncertain":
            notice = "Estado não confirmado. O Studio consulta o histórico sem reenviar."
            pending = []
        elif self.refresh_notice and phase != "disconnected":
            notice = self.refresh_notice
        data = dict(mode="control", runId=self.run_id, phase=phase, version=self.version,
                    events=self.events, confirmed=self.confirmed, pending=pending,
                    refreshStale=stale,
                    canSend=(phase in ("ready", *TERMINAL) and not self.active
                             and not self.child_start_pending and not self.incomplete
                             and not self.unconfirmed and not stale))
        if notice:
            data["notice"] = notice
        usage = {role: self.usage[key] for key, role in self.roles.items() if key in self.usage}
        if usage:
            data["usage"] = usage
        return data

    def state(self):
        if not self.operation.acquire(blocking=False):
            with self.lock:
                return self._state(busy=True)
        try:
            if not self.closed:
                self._try_refresh()
            with self.lock:
                return self._state()
        finally:
            self.operation.release()

    def start(self, params):
        self._connect()
        result = self.client.call("thread/start", params)
        thread = result["thread"]
        root = string(thread["id"])
        if thread["turns"]:
            raise ValueError
        snapshot(root, lambda _: thread, self.repo)
        with self.lock:
            self.root = root
            self.roles[root] = "orchestrator"
        return result

    def _send(self, body):
        if not self.root:
            self.start({"cwd": str(self.repo)})
        with self.lock:
            self.unconfirmed = body["requestId"]
        try:
            result = self.client.call("turn/start", {
                "threadId": self.root, "clientUserMessageId": body["requestId"],
                "input": [{"type": "text", "text": body["text"]}],
            })
        except Rejected:
            with self.lock:
                self.unconfirmed = None
            raise
        with self.lock:
            turn = result["turn"]
            if turn["id"] == self.turn or turn["status"] not in (*TERMINAL, "inProgress"):
                raise ValueError
            self._confirm(turn["id"])
            if turn["status"] in TERMINAL:
                self._finish(self.root, self.turn, turn["status"])

    def _answer(self, body):
        token = string(body.get("id"))
        if token not in self.requests or self.phase in ("uncertain", "disconnected"):
            raise RuntimeError
        rpc, key, item, keys = self.requests[token]
        if not self._allowed(key):
            raise RuntimeError
        result = response(item, keys, body)
        del self.requests[token]
        try:
            self.client.write({"id": rpc, "result": result})
        except OSError:
            raise RuntimeError from None

    def _interrupt_target(self):
        if self.phase != "running" or not self.turn or self.active.get(self.root) != self.turn:
            raise RuntimeError
        return self.root, self.turn

    def action(self, body):
        if not isinstance(body, dict):
            raise ValueError
        action = body.get("action")
        if action == "send":
            if set(body) != {"action", "version", "requestId", "text"}:
                raise ValueError
            string(body["text"])
            request = UUID(string(body["requestId"]))
            if str(request) != body["requestId"]:
                raise ValueError
        elif action == "interrupt":
            if set(body) != {"action", "version"}:
                raise ValueError
        elif action != "answer":
            raise ValueError

        with self.operation:
            if self.closed or self.detached or (self.client and self.client.dead and self.root):
                raise RuntimeError
            if action == "interrupt":
                with self.lock:
                    if self.version != body["version"]:
                        raise RuntimeError
                    target = self._interrupt_target()
            self._try_refresh()
            with self.lock:
                if self.detached or (self.client and self.client.dead and self.root):
                    raise RuntimeError
                if action == "answer":
                    return self._answer(body)
                if action == "send":
                    if (self.version != body["version"] or self.phase not in ("ready", *TERMINAL)
                            or self.active or self.child_start_pending or self.incomplete
                            or request in self.seen or self.unconfirmed or self.refresh_notice):
                        raise RuntimeError
                    self.seen.add(request)
                    self.phase = "sending"
                else:
                    if self._interrupt_target() != target:
                        raise RuntimeError
                    self.phase = "stopping"
                self.revision += 1
                self.notice = None
            try:
                if action == "send":
                    self._send(body)
                else:
                    self.client.call("turn/interrupt", {"threadId": target[0], "turnId": target[1]})
            except Exception as error:
                with self.lock:
                    if action == "send":
                        self.phase = "uncertain" if self.unconfirmed else "failed"
                        self.notice = "O envio não foi confirmado."
                    elif self.phase == "stopping":
                        # Reconcile on the next read before offering another interrupt.
                        self.phase = "running" if isinstance(error, Rejected) else "uncertain"
                        self.notice = "Não foi possível confirmar a interrupção."
                raise RuntimeError from None

    def close(self):
        with self.operation:
            with self.lock:
                self.closed = True
                self.requests.clear()
            if self.client:
                self.client.close()
