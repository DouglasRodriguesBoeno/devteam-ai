"""Offline stdio protocol tests. No Codex installation or inference required."""

import json
import unittest
from queue import Queue
from threading import Event, Thread
from unittest.mock import Mock, patch
from uuid import uuid4

if __package__:
    from . import control
else:
    import control


class Pipe:
    """Interactive JSONL peer. Keep stdout open between calls, like app-server."""

    def __init__(self):
        self.lines = Queue()
        self.process = Mock()
        self.process.poll.return_value = None
        self.process.stdout.__enter__ = Mock(return_value=self.process.stdout)
        self.process.stdout.__exit__ = Mock(return_value=False)
        self.process.stdout.__iter__ = Mock(side_effect=lambda: iter(self.lines.get, None))
        self.process.stdin.write.side_effect = self.write
        self.process.stdin.close.side_effect = lambda: self.lines.put(None)
        self.calls = []
        self.answers = []
        self.root = dict(id="private-root", cwd=str(control.REPO), turns=[], status={"type": "idle"})
        self.threads = {self.root["id"]: self.root}
        self.hooks = {}

    def emit(self, **message):
        self.lines.put(json.dumps(message).encode() + b"\n")

    def write(self, data):
        message = json.loads(data)
        if "method" not in message:
            self.answers.append(message)
            return
        self.calls.append(message)
        method, params = message["method"], message["params"]
        if "id" not in message:
            return
        rpc = message["id"]
        result = {}
        if method == "thread/start":
            result = {"thread": self.root}
        elif method == "turn/start":
            turn = dict(id="turn-" + str(len(self.root["turns"])), status="inProgress", items=[
                dict(type="userMessage", id="user", clientId=params["clientUserMessageId"],
                     content=params["input"])])
            self.root["turns"].append(turn)
            self.root["status"]["type"] = "active"
            result = {"turn": turn}
        elif method == "thread/read":
            result = {"thread": self.threads[params["threadId"]]}
        if method in self.hooks:
            self.hooks[method](rpc, result)
        else:
            self.emit(id=rpc, result=result)

    def params(self, method):
        return [m["params"] for m in self.calls if m["method"] == method]

    def request(self, rpc, kind="command", **params):
        method = next(m for m, k in control.METHODS.items() if k == kind)
        p = dict(threadId=self.root["id"], turnId=self.root["turns"][-1]["id"],
                 itemId="private-item", startedAtMs=12)
        self.emit(method=method, id=rpc, params={**p, **params})

    def finish(self, status="completed"):
        turn = self.root["turns"][-1]
        turn.update(status=status, completedAt=10)
        self.root["status"]["type"] = "idle"
        self.emit(method="turn/completed", params=dict(threadId=self.root["id"], turn=turn))

    def child(self):
        self.root["turns"][-1]["items"].append(dict(
            id="spawn", type="subAgentActivity", kind="started", agentThreadId="private-child"))
        child = self.threads["private-child"] = dict(
            id="private-child", cwd=str(control.REPO), parentThreadId=self.root["id"],
            agentRole="developer", turns=[dict(id="child-turn", status="inProgress", items=[])])
        return child


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.pipe = Pipe()
        self.launcher = "C:\\npm with spaces\\codex.cmd"
        self.enterContext(patch.object(control.shutil, "which", return_value=self.launcher))
        self.popen = self.enterContext(patch.object(
            control.subprocess, "Popen", return_value=self.pipe.process))
        self.controller = control.Controller()
        self.addCleanup(self.controller.close)
        self.state = self.controller.state
        self.act = self.controller.action

    def send(self, text="Teste"):
        return dict(action="send", requestId=str(uuid4()), text=text, version=self.state()["version"])

    def answer(self, token, decision):
        self.act(dict(action="answer", id=token, decision=decision))

    def test_lazy_single_thread_and_duplicate_guards(self):
        initial = self.state()
        self.assertEqual(initial["phase"], "ready")
        self.assertEqual(initial["mode"], "control")
        self.assertIsNone(initial["confirmed"])
        self.popen.assert_not_called()
        body = self.send('Olá\n" & echo %PATH%')
        self.act(body)
        state = self.state()
        self.assertEqual(state["phase"], "running")
        self.assertEqual(state["confirmed"], body["requestId"])
        self.assertEqual(state["events"][-1]["text"], body["text"])
        self.assertEqual(state, self.state())
        self.assertEqual(state["runId"], initial["runId"])
        self.assertNotIn("private-root", json.dumps(state))
        self.assertEqual(self.popen.call_args.args[0],
                         [self.launcher, "app-server", "--listen", "stdio://"])
        self.assertEqual(self.popen.call_args.kwargs["cwd"], control.REPO)
        self.assertEqual([c["method"] for c in self.pipe.calls[:4]],
                         ["initialize", "initialized", "thread/start", "turn/start"])
        self.assertEqual(self.pipe.params("thread/start"), [{"cwd": str(control.REPO)}])
        self.assertEqual(self.pipe.params("turn/start"), [{
            "threadId": "private-root", "clientUserMessageId": body["requestId"],
            "input": [{"type": "text", "text": body["text"]}]}])
        with self.assertRaises(RuntimeError):
            self.act(self.send())
        self.pipe.finish()
        self.assertEqual(self.state()["phase"], "completed")
        for duplicate in (body, dict(body, requestId=str(uuid4())), dict(body, version=state["version"])):
            with self.assertRaises(RuntimeError):
                self.act(duplicate)
        self.act(self.send("Continue"))
        self.assertEqual(len(self.pipe.params("thread/start")), 1)
        self.assertEqual(self.pipe.params("turn/start")[1]["threadId"], "private-root")
        self.pipe.finish("failed")
        self.assertEqual(self.state()["phase"], "failed")

    def test_reject_untrusted_actions_and_wrong_root(self):
        for body in (None, {}, dict(action="resume"), dict(self.send(), threadId="external"),
                     self.send("  "), dict(self.send(), requestId="oops"),
                     dict(action="interrupt", version="...", turnId="external")):
            with self.assertRaises(ValueError):
                self.act(body)
        self.popen.assert_not_called()
        self.pipe.root["cwd"] = str(control.REPO.parent)
        with self.assertRaises(RuntimeError):
            self.act(self.send())
        self.assertEqual(self.pipe.params("turn/start"), [])

    def test_interleaved_requests_during_send_and_wrong_reply_ids(self):
        received, resume = Event(), Event()

        def during(rpc, result):
            self.pipe.emit(id=rpc + 900, result={"turn": {}})
            self.pipe.request(rpc, command="git status", cwd=str(control.REPO),
                              reason="token=FAKE", availableDecisions=[
                                  "accept", "acceptForSession", "decline", {"applyNetworkPolicyAmendment": {}}])
            self.pipe.emit(id="unsupported", method="item/tool/call", params={})
            received.set()
            resume.wait(3)
            self.pipe.emit(id=rpc, result=result)

        self.pipe.hooks["turn/start"] = during
        body = self.send()
        worker = Thread(target=self.act, args=(body,))
        worker.start()
        self.assertTrue(received.wait(2))
        self.assertEqual(self.state()["phase"], "sending")
        resume.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        state = self.state()
        self.assertEqual(state["phase"], "waiting")
        self.assertEqual(len(self.pipe.answers), 1)
        self.assertIn("error", self.pipe.answers[0])
        prompt, = state["pending"]
        self.assertIn("git status", prompt["context"])
        self.assertNotIn("FAKE", json.dumps(state))
        self.assertEqual(prompt["decisions"], ["accept", "decline"])
        for decision in ("acceptForSession", "cancel", "other"):
            with self.assertRaises(ValueError):
                self.answer(prompt["id"], decision)
        self.answer(prompt["id"], "accept")
        self.assertEqual(self.pipe.answers[-1], {"id": 3, "result": {"decision": "accept"}})
        with self.assertRaises(RuntimeError):
            self.answer(prompt["id"], "decline")
        self.assertEqual(self.state()["phase"], "running")

    def test_uncertain_until_unique_client_id_no_resend(self):
        def lose(rpc, result):
            result["turn"]["items"][0].pop("clientId")
            self.late = dict(id=rpc, result=result)

        self.pipe.hooks["turn/start"] = lose
        body = self.send()
        with patch.object(control, "TIMEOUT", 0.15), self.assertRaises(RuntimeError):
            self.act(body)
        self.pipe.emit(**self.late)
        self.assertEqual(self.state()["phase"], "uncertain")
        self.assertIsNone(self.state()["confirmed"])
        self.pipe.finish()
        with self.assertRaises(RuntimeError):
            self.act(self.send("Mesmo texto não confirma"))
        items = self.pipe.root["turns"][0]["items"]
        items[0]["clientId"] = body["requestId"]
        items.append(dict(items[0], id="other"))
        self.assertIsNone(self.state()["confirmed"])
        items.pop()
        self.assertEqual(self.state()["confirmed"], body["requestId"])
        self.assertEqual(self.state()["phase"], "completed")
        self.assertEqual(len(self.pipe.params("turn/start")), 1)

    def test_eof_reconciles_read_only_never_resumes_or_replays(self):
        body = self.send()
        self.pipe.hooks["turn/start"] = lambda *_: self.pipe.lines.put(None)
        with self.assertRaises(RuntimeError):
            self.act(body)
        second = Pipe()
        second.threads = self.pipe.threads
        self.popen.return_value = second.process
        state = self.state()
        self.assertEqual(state["phase"], "disconnected")
        self.assertEqual(state["confirmed"], body["requestId"])
        self.assertEqual(state["pending"], [])
        with self.assertRaises(RuntimeError):
            self.act(self.send())
        self.assertEqual({c["method"] for c in second.calls},
                         {"initialize", "initialized", "thread/read"})

    def test_windows_command_scope_and_masking(self):
        shell = r'"C:\Windows\system32\WindowsPowerShell\v1.0\powershell.exe" -Command '
        command = shell + '"git status"'
        scope, _ = control.prompt("command", dict(command=command, cwd=str(control.REPO)), None)
        self.assertIn("accept", scope["decisions"])
        self.assertIn(command, scope["context"])
        for text in [shell + "token=FAKE", shell + r"C:\Users\FAKE\file", r'"C:\FAKE\cmd.exe" echo']:
            item, _ = control.prompt("command", dict(command=text), None)
            self.assertNotIn("accept", item["decisions"])
            self.assertNotIn("FAKE", item["context"])

    def test_first_read_rejected_does_not_resend(self):
        self.act(self.send())
        def first_read(rpc, result):
            del self.pipe.hooks["thread/read"]
            self.pipe.emit(id=rpc, error={"code": -32600})
        self.pipe.hooks["thread/read"] = first_read
        self.assertEqual(self.state()["phase"], "running")
        self.assertEqual(len(self.pipe.params("turn/start")), 1)

    def test_read_timeout_preserves_snapshot_and_dispatches_requests(self):
        body = self.send()
        self.act(body)
        self.pipe.request("known", command="git status")
        before = self.state()
        prompt, = before["pending"]
        reads = len(self.pipe.params("thread/read"))
        delayed = {}

        def hold(rpc, result):
            delayed.update(id=rpc, result=result)
            self.pipe.emit(id=rpc + 1000, result=result)
            self.pipe.request(rpc, command="git status", itemId="another-item")
            self.pipe.emit(method="thread/tokenUsage/updated", params={
                "threadId": self.pipe.root["id"],
                "tokenUsage": {"total": dict(inputTokens=2, cachedInputTokens=0,
                                             outputTokens=1, totalTokens=3)},
            })

        self.pipe.hooks["thread/read"] = hold
        with patch.object(control, "REFRESH_TIMEOUT", 0.05), self.assertLogs(control.RPC_LOG, "DEBUG") as logs:
            stale = self.state()
            self.assertEqual(stale["phase"], "waiting")
            self.assertTrue(stale["refreshStale"])
            self.assertEqual(stale["events"], before["events"])
            self.assertEqual(stale["confirmed"], body["requestId"])
            self.assertEqual(stale["pending"][0], prompt)
            self.assertEqual(stale["usage"]["orchestrator"]["totalTokens"], 3)
            self.assertIsNone(self.pipe.process.poll())
            self.assertFalse(self.controller.client.dead)
            self.assertFalse(stale["canSend"])
            self.assertEqual(stale, self.state())
            self.answer(stale["pending"][1]["id"], "accept")
        self.assertEqual(len(self.pipe.params("thread/read")), reads + 1)
        self.assertEqual(self.pipe.answers[-1], {"id": delayed["id"], "result": {"decision": "accept"}})
        self.assertIn(f"thread/read id={delayed['id']} timeout", "\n".join(logs.output))
        self.assertNotIn("private-root", "\n".join(logs.output))
        self.assertNotIn("git status", "\n".join(logs.output))

        def reject_interrupt(rpc, _):
            self.pipe.emit(**delayed)
            self.pipe.emit(id=rpc, error={"code": -1})

        self.pipe.hooks["turn/interrupt"] = reject_interrupt
        with patch.object(control, "REFRESH_TIMEOUT", 0.05), self.assertRaises(RuntimeError):
            self.act(dict(action="interrupt", version=stale["version"]))
        restored = self.state()
        self.assertFalse(restored["refreshStale"])
        self.assertEqual(restored["pending"], [prompt])
        self.assertEqual(restored["events"], before["events"])
        self.assertEqual(len(self.pipe.params("thread/read")), reads + 1)
        self.assertEqual(self.pipe.params("turn/interrupt"),
                         [dict(threadId="private-root", turnId="turn-0")])
        self.assertEqual(len(self.pipe.params("thread/start")), 1)
        self.assertEqual(len(self.pipe.params("turn/start")), 1)

    def test_late_snapshot_cannot_undo_completion_notification(self):
        self.act(self.send())
        before = self.state()
        delayed = {}
        self.pipe.hooks["thread/read"] = lambda rpc, result: delayed.update(
            id=rpc, result=json.loads(json.dumps(result)))
        with patch.object(control, "REFRESH_TIMEOUT", 0.05):
            self.assertTrue(self.state()["refreshStale"])
        self.pipe.finish()
        self.pipe.emit(**delayed)
        stale = self.state()
        self.assertEqual(stale["phase"], "completed")
        self.assertEqual(stale["events"], before["events"])
        self.assertFalse(stale["canSend"])
        self.assertTrue(stale["refreshStale"])
        del self.pipe.hooks["thread/read"]
        self.assertTrue(self.state()["canSend"])
        self.assertEqual(len(self.pipe.params("turn/start")), 1)

    def test_eof_during_read_keeps_snapshot_and_expires_control(self):
        body = self.send()
        self.act(body)
        self.pipe.request("known", command="git status")
        before = self.state()
        self.pipe.hooks["thread/read"] = lambda *_: self.pipe.lines.put(None)
        state = self.state()
        self.assertTrue(self.controller.client.dead)
        self.assertEqual(state["phase"], "disconnected")
        self.assertEqual(state["events"], before["events"])
        self.assertEqual(state["confirmed"], body["requestId"])
        self.assertEqual(state["pending"], [])
        self.assertFalse(state["canSend"])
        with self.assertRaises(RuntimeError):
            self.answer(before["pending"][0]["id"], "accept")
        self.assertEqual(self.pipe.answers, [])
        self.assertEqual(len(self.pipe.params("turn/start")), 1)

    def test_child_read_timeout_keeps_verified_child_events_and_approval(self):
        self.act(self.send())
        self.pipe.child()
        self.pipe.request("child", threadId="private-child", turnId="child-turn", command="dir")
        before = self.state()
        self.assertEqual(before["pending"][0]["role"], "developer")
        delayed = {}

        def hold_child(rpc, result):
            if result["thread"]["id"] == self.pipe.root["id"]:
                self.pipe.emit(id=rpc, result=result)
            else:
                delayed.update(id=rpc, result=result)

        self.pipe.hooks["thread/read"] = hold_child
        with patch.object(control, "REFRESH_TIMEOUT", 0.05):
            stale = self.state()
            self.assertTrue(stale["refreshStale"])
            self.assertEqual(stale["events"], before["events"])
            self.assertEqual(stale["pending"], before["pending"])
            self.assertEqual(stale, self.state())
        self.assertEqual(self.pipe.params("thread/read").count(
            {"threadId": "private-child", "includeTurns": True}), 2)
        self.pipe.emit(**delayed)
        self.assertEqual(self.state(), before)

    def test_interrupt_exact_active_turn_and_independent_child(self):
        self.act(self.send())
        child = self.pipe.child()
        version = self.state()["version"]
        stop = dict(action="interrupt", version=version)
        self.act(stop)
        self.assertEqual(self.state()["phase"], "stopping")
        with self.assertRaises(RuntimeError):
            self.act(dict(stop, version=self.state()["version"]))
        self.pipe.finish("interrupted")
        state = self.state()
        self.assertEqual(state["phase"], "interrupted")
        self.assertFalse(state["canSend"])
        self.assertEqual([e["type"] for e in state["events"] if e["role"] == "developer"], ["start"])
        with self.assertRaises(RuntimeError):
            self.act(self.send())
        child["turns"][0]["status"] = "completed"
        self.act(self.send())
        with self.assertRaises(RuntimeError):
            self.act(stop)
        self.assertEqual(self.pipe.params("turn/interrupt"),
                         [dict(threadId="private-root", turnId="turn-0")])

    def test_unconfirmed_child_blocks_send_until_confirmed_terminal(self):
        self.act(self.send())
        child = self.pipe.child()
        self.act(dict(action="interrupt", version=self.state()["version"]))
        self.pipe.finish("interrupted")
        child["status"] = {"type": "notLoaded"}
        turn = child["turns"][0]
        for status in ("interrupted", "inProgress", "completed"):
            with self.subTest(status=status):
                turn["status"] = status
                if status == "inProgress":
                    child["status"]["type"] = "active"
                else:
                    child["status"]["type"] = "notLoaded"
                state = self.state()
                self.assertEqual(state["phase"], "interrupted")
                self.assertFalse(state["canSend"])
                with self.assertRaises(RuntimeError):
                    self.act(self.send())
        self.assertEqual(len(self.pipe.params("turn/start")), 1)
        turn["completedAt"] = 12
        self.assertTrue(self.state()["canSend"])
        self.act(self.send())

    def test_interrupt_timeout_restores_prompt_and_allows_explicit_retry(self):
        self.act(self.send())
        self.pipe.request(7, command="git status")
        before = self.state()
        self.pipe.hooks["turn/interrupt"] = lambda *_: None
        with patch.object(control, "TIMEOUT", 0.15), self.assertRaises(RuntimeError):
            self.act(dict(action="interrupt", version=before["version"]))
        del self.pipe.hooks["turn/interrupt"]
        after = self.state()
        self.assertEqual(after["phase"], "waiting")
        self.assertEqual(after["pending"], before["pending"])
        self.assertEqual(len(self.pipe.params("turn/interrupt")), 1)
        self.assertEqual(self.pipe.answers, [])
        self.act(dict(action="interrupt", version=after["version"]))
        self.assertEqual(len(self.pipe.params("turn/interrupt")), 2)
        self.assertEqual(self.state()["phase"], "stopping")

    def test_interrupt_from_fresh_view_survives_refresh_timeout(self):
        self.act(self.send())
        fresh = self.state()
        self.assertFalse(fresh["refreshStale"])
        self.pipe.hooks["thread/read"] = lambda *_: None
        with patch.object(control, "REFRESH_TIMEOUT", 0.05):
            self.act(dict(action="interrupt", version=fresh["version"]))
            self.assertTrue(self.state()["refreshStale"])
        self.assertEqual(self.pipe.params("turn/interrupt"),
                         [dict(threadId="private-root", turnId="turn-0")])

    def test_interrupt_from_stale_view_survives_refresh_recovery(self):
        self.act(self.send())
        delayed = {}
        self.pipe.hooks["thread/read"] = lambda rpc, result: delayed.update(id=rpc, result=result)
        with patch.object(control, "REFRESH_TIMEOUT", 0.05):
            stale = self.state()
        self.assertTrue(stale["refreshStale"])
        self.pipe.emit(**delayed)
        del self.pipe.hooks["thread/read"]
        self.act(dict(action="interrupt", version=stale["version"]))
        self.assertFalse(self.state()["refreshStale"])
        self.assertEqual(self.pipe.params("turn/interrupt"),
                         [dict(threadId="private-root", turnId="turn-0")])

    def test_interrupt_refuses_when_refresh_reports_a_different_turn(self):
        self.act(self.send())
        version = self.state()["version"]
        self.pipe.root["turns"][-1].update(status="completed", completedAt=10)
        self.pipe.root["turns"].append(dict(id="another-turn", status="inProgress", items=[]))
        with self.assertRaises(RuntimeError):
            self.act(dict(action="interrupt", version=version))
        self.assertEqual(self.pipe.params("turn/interrupt"), [])

    def test_late_approval_for_completed_item_missing_from_history(self):
        self.act(self.send())
        self.pipe.emit(method="item/completed", params=dict(
            threadId="private-root", turnId="turn-0", item={"id": "private-item"}))
        self.pipe.request(9, command="git status")
        self.assertEqual(self.state()["pending"], [])
        self.assertEqual(self.pipe.answers[0]["id"], 9)
        self.assertIn("error", self.pipe.answers[0])

    def test_unreadable_child_does_not_disable_root_interrupt(self):
        self.act(self.send())
        child = self.pipe.child()
        child["parentThreadId"] = "foreign"
        child["turns"][0]["items"].append(dict(type="agentMessage", id="m", text="hidden"))
        state = self.state()
        self.assertEqual(state["phase"], "running")
        self.assertIn("filhos", state["notice"])
        self.assertNotIn("hidden", json.dumps(state))
        self.act(dict(action="interrupt", version=state["version"]))
        self.pipe.finish("interrupted")
        self.assertEqual(self.state()["phase"], "interrupted")
        with self.assertRaises(RuntimeError):
            self.act(self.send())

    def test_running_version_cannot_send_after_completion(self):
        self.act(self.send())
        queued = self.send()
        self.pipe.finish()
        with self.assertRaises(RuntimeError):
            self.act(queued)
        self.assertEqual(len(self.pipe.params("turn/start")), 1)

    def test_explicit_rejection_and_transient_read_error_are_safe(self):
        def reject(rpc, result):
            self.pipe.emit(id=rpc, error={"code": -1, "message": "FAKE"})

        self.pipe.hooks["thread/start"] = reject
        with self.assertRaises(RuntimeError) as rejected:
            self.act(self.send())
        self.assertNotIn("FAKE", str(rejected.exception))
        self.assertEqual(self.state()["phase"], "failed")
        del self.pipe.hooks["thread/start"]
        self.act(self.send())
        self.pipe.hooks["thread/read"] = reject
        stale = self.state()
        self.assertEqual(stale["phase"], "running")
        self.assertTrue(stale["refreshStale"])
        del self.pipe.hooks["thread/read"]
        restored = self.state()
        self.assertEqual(restored["phase"], "running")
        self.assertFalse(restored["refreshStale"])
        self.assertNotIn("notice", restored)
        self.assertEqual(len(self.pipe.params("turn/start")), 1)

    def test_child_usage_totals_and_approval_expiration(self):
        self.act(self.send())
        self.pipe.child()
        for thread, n in [("private-root", 5), ("private-child", 2), ("private-child", 7),
                          ("private-child", 7), ("unknown", 100)]:
            total = dict(inputTokens=n, cachedInputTokens=1, outputTokens=3, totalTokens=n+3,
                         reasoningOutputTokens=2)
            self.pipe.emit(method="thread/tokenUsage/updated",
                           params=dict(threadId=thread, tokenUsage=dict(total=total)))
        self.pipe.request("child", threadId="private-child", turnId="child-turn", command="dir")
        self.pipe.request("foreign", threadId="unknown", command="hidden")
        self.pipe.request("old", turnId="wrong", command="hidden")
        state = self.state()
        self.assertEqual(state["usage"]["developer"], dict(
            inputTokens=7, cachedInputTokens=1, outputTokens=3, totalTokens=10))
        self.assertEqual(state["usage"]["orchestrator"]["totalTokens"], 8)
        prompt, = state["pending"]
        self.assertEqual(prompt["role"], "developer")
        self.pipe.emit(method="serverRequest/resolved",
                       params=dict(threadId="private-child", requestId="child"))
        with self.assertRaises(RuntimeError):
            self.answer(prompt["id"], "accept")
        self.pipe.request(5, command="dir")
        token = self.state()["pending"][0]["id"]
        self.pipe.finish()
        with self.assertRaises(RuntimeError):
            self.answer(token, "accept")
        self.assertFalse(any("result" in reply for reply in self.pipe.answers))

    def test_file_scope_permissions_and_redaction(self):
        self.act(self.send())
        self.pipe.emit(method="item/started", params=dict(threadId="private-root", turnId="turn-0",
            item=dict(id="private-item", type="fileChange", changes=[
                dict(path=str(control.REPO / "a b.txt"), kind={"type": "update"}, diff="FAKE")])))
        self.pipe.request("a", "file")
        self.pipe.request("b", "file", grantRoot=str(control.REPO))
        self.pipe.request("c", "permissions", permissions={"network": {"enabled": True}})
        self.pipe.request("d", command="test --password FAKE", additionalPermissions={})
        state = self.state()
        self.assertNotIn("FAKE", json.dumps(state))
        file, session, extra, command = state["pending"]
        self.assertIn("a b.txt", file["context"])
        self.assertIn("rede", extra["context"])
        for item in (session, extra, command):
            with self.assertRaises(ValueError):
                self.answer(item["id"], "accept")
        self.answer(file["id"], "accept")
        self.answer(session["id"], "cancel")
        self.answer(extra["id"], "decline")
        self.answer(command["id"], "decline")
        self.assertEqual([a["result"] for a in self.pipe.answers], [
            {"decision": "accept"}, {"decision": "cancel"}, {"permissions": {}, "scope": "turn"},
            {"decision": "decline"}])

    def test_input_options_free_text_and_secret(self):
        self.act(self.send())
        question = dict(id="private-id", header="H", question="Escolha",
                        options=[dict(label="Sim", description="ok")])
        self.pipe.request(7, "question", questions=[dict(question, isSecret=True)])
        self.pipe.request(8, "question", questions=[
            question, dict(question, id="other", isOther=True), dict(question, id="free", options=None)])
        state = self.state()
        self.assertNotIn("private-id", json.dumps(state))
        self.assertIn("error", self.pipe.answers[0])
        item, = state["pending"]
        a, b, c = [q["id"] for q in item["questions"]]
        body = dict(action="answer", id=item["id"])
        for answers in ({}, {a: "Sim"}, {a: "Não", b: "X", c: "Y"}, {a: "Sim", b: "", c: "Y"}):
            with self.assertRaises(ValueError):
                self.act(dict(body, answers=answers))
        self.act(dict(body, answers={a: "Sim", b: "X", c: "Y"}))
        self.assertEqual(self.pipe.answers[-1], {"id": 8, "result": {"answers": {
            "private-id": {"answers": ["Sim"]}, "other": {"answers": ["X"]},
            "free": {"answers": ["Y"]}}}})
        self.assertEqual(self.state()["pending"], [])


if __name__ == "__main__":
    unittest.main()
