"""Offline tests for the local read-only adapter."""

import io
import json
import unittest
from http.client import HTTPConnection
from threading import Thread
from unittest.mock import Mock, patch

if __package__:
    from . import server
else:
    import server


def thread(key, *items, role=None, parent=None, status="completed"):
    return {
        "id": key, "cwd": str(server.REPO), "agentRole": role, "parentThreadId": parent,
        "turns": [{"id": "turn", "status": status, "startedAt": 1, "completedAt": 3,
                   "items": list(items)}],
    }


class SnapshotTests(unittest.TestCase):
    def test_moderation_precedes_projection_and_verdict(self):
        for display in ({"mode": "hide", "version": 1}, {"mode": "block", "version": 1},
                        {"mode": "new", "version": 1}, {"mode": "show", "version": 2},
                        {"mode": "show", "version": 1, "trustedContacts": "future"},
                        None, {}, "malformed"):
            with self.subTest(display=display):
                moderation = dict(moderated=True, display=display)
                items = [dict(type="agentMessage", id=phase, text="FAIL private",
                              phase=phase, moderation=moderation)
                         for phase in ("commentary", "final_answer")]
                root = thread("root", dict(type="subAgentActivity", id="a",
                                           kind="started", agentThreadId="q"))
                qa = thread("q", *items, role="qa", parent="root")
                data = server.snapshot("root", {"root": root, "q": qa}.__getitem__)
                self.assertNotIn("FAIL", json.dumps(data))
                self.assertEqual([e["type"] for e in data["events"] if e["role"] == "qa"],
                                 ["start", "completed"])
        for moderation in (None, {"moderated": False}, {"moderated": True, "display": {
                "mode": "show", "version": 1, "trustedContacts": "skip"}}):
            item = dict(type="agentMessage", text="Public", moderation=moderation)
            self.assertEqual(server.item_event(item, "qa", {})["text"], "Public")

    def test_public_preserves_guide_markup_and_masks_private_text(self):
        guide = (
            "Enter `/status`. Open [the local office](http://127.0.0.1:4317) "
            "and follow the [existing workflow](../README.md#2-start-an-agent-session)."
        )
        self.assertEqual(server.public(guide), guide)

        path = r"C:\Users\example\private\notes.txt"
        token = "sk-" + "x" * 40
        for private_text, expected in (
            (path, "[…]"),
            (token, "[…]"),
            ("/status/private", "[…]"),
            ("AWS_SECRET_ACCESS_KEY=example", "AWS_[…]"),
        ):
            with self.subTest(private_text=private_text):
                self.assertEqual(server.public(f"{guide} {private_text}"), f"{guide} {expected}")
        self.assertIsNone(server.public(None))

    def test_credentials_in_task_text(self):
        task = ("Check\nAWS_SECRET_ACCESS_KEY=FAKE_EXAMPLE\nAWS_ACCESS_KEY_ID=FAKE_ID\n"
                '"private_key": "FAKE_VALUE"\n--aws-secret-access-key FAKE_OTHER')
        root = thread("root", dict(type="userMessage", id="t", content=[dict(type="text", text=task)]))
        data = server.snapshot("root", lambda _: root)
        self.assertNotIn("FAKE", json.dumps(data))
        self.assertIn("Check", data["events"][1]["text"])

    def test_only_completed_sends_have_targets(self):
        children = {"d": {"agentRole": "developer"}}
        for tool in ("sendMessage", "sendInput", "followupTask"):
            for status in ("inProgress", "interrupted", "failed", "completed", None, "future"):
                item = dict(type="collabAgentToolCall", tool=tool, status=status,
                            receiverThreadIds=["d"])
                event = server.item_event(item, "orchestrator", children)
                self.assertEqual(event.get("status"), None if status == "future" else status)
                self.assertEqual(event.get("target"), "developer" if status == "completed" else None)
        for kind, status in (("commandExecution", "declined"), ("fileChange", "failed"),
                             ("mcpToolCall", "inProgress"), ("dynamicToolCall", "completed")):
            event = server.item_event(dict(type=kind, status=status), "qa", {})
            self.assertEqual(event["status"], status)
        tool = dict(type="dynamicToolCall", status="completed", success=False)
        self.assertEqual(server.item_event(tool, "qa", {})["status"], "failed")

    def test_handoffs_bound_child_turns_without_inventing_times(self):
        def activity(key, kind):
            return dict(type="subAgentActivity", agentThreadId=key, kind=kind, id=key+kind)

        def result(text):
            return dict(type="agentMessage", phase="final_answer", id="r", text=text)

        root = thread("root", activity("q", "started"), activity("q", "completed"),
                      activity("d", "started"), activity("d", "completed"), result("Done"))
        root["turns"][0].update(startedAt=4, completedAt=8)
        qa = thread("q", result("FAIL"), role="qa", parent="root")
        dev = thread("d", result("Fixed"), role="developer", parent="root")
        for child in (qa, dev):
            child["turns"][0].update(startedAt=None, completedAt=None)
        for stamp in (None, 5500):
            qa["turns"][0]["items"][0]["startedAtMs"] = stamp
            events = server.snapshot("root", {"root": root, "q": qa, "d": dev}.__getitem__)["events"]
            self.assertEqual([e.get("text", e["type"]) for e in events], [
                "start", "started", "start", "FAIL", "completed", "completed",
                "started", "start", "Fixed", "completed", "completed", "Done", "completed"])
            self.assertEqual([e["at"] for e in events], [4000, None, None, stamp] + [None]*8 + [8000])
            self.assertEqual([e.get("target") for e in events if e.get("target")],
                             ["qa", "orchestrator", "developer", "orchestrator"])
            self.assertFalse(any(k.startswith("_") for e in events for k in e))

    def test_later_child_turn_stays_after_confirmed_followup(self):
        def join(key):
            return dict(type="subAgentActivity", agentThreadId="d", kind="completed", id=key)

        root = thread("root", dict(type="subAgentActivity", id="a", kind="started", agentThreadId="d"),
                      join("first"), dict(type="collabAgentToolCall", id="send", tool="sendMessage",
                                          status="completed", receiverThreadIds=["d"], startedAtMs=2200),
                      join("second"))
        dev = thread("d", role="developer", parent="root")
        dev["turns"] = [dict(id=key, status="completed", items=[
            dict(type="agentMessage", id="result", text=key, phase="final_answer")
        ]) for key in ("original", "revision")]
        events = server.snapshot("root", {"root": root, "d": dev}.__getitem__)["events"]
        self.assertEqual([e["text"] for e in events if "text" in e],
                         ["started", "original", "completed", "sendMessage", "revision", "completed"])

    def test_verified_handoffs_stable_ids_and_separate_verdict(self):
        activity = dict(type="subAgentActivity", agentPath="/root/developer", agentThreadId="q",
                        id="ref", kind="started", startedAtMs=1100)
        root = thread("root", activity, activity, dict(activity, id="send", kind="interacted",
                                                       startedAtMs=1200))
        child = thread("q", dict(type="agentMessage", id="ref", text="FAIL", phase="final_answer",
                                 startedAtMs=1800), role="qa", parent="root")
        child["agentNickname"] = "Ada"
        read = Mock(side_effect={"root": root, "q": child}.__getitem__)
        data = server.snapshot("root", read)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(data, server.snapshot("root", read))
        self.assertEqual(data["mode"], "live")
        events = data["events"]
        self.assertEqual(len(set(e["id"] for e in events)), 7)
        self.assertEqual([e["at"] for e in events], [1000, 1000, 1100, 1200, 1800, 3000, 3000])
        self.assertEqual([e["target"] for e in events if "target" in e], ["qa", "qa", "orchestrator"])
        qa = [e for e in events if e["role"] == "qa"]
        self.assertEqual([e["type"] for e in qa], ["start", "result", "completed"])
        self.assertEqual(qa[1]["text"], "FAIL")
        self.assertEqual(qa[1]["name"], "Ada")
        self.assertEqual(qa[1]["parent"], data["runId"])

    def test_reject_unrelated_or_invalid_threads(self):
        root = thread("root", dict(type="subAgentActivity", id="ref", agentThreadId="d"))
        child = thread("d", role="developer", parent="root")
        for key, changes in [
            ("root", dict(id="other")), ("root", dict(parentThreadId="other")),
            ("root", dict(cwd=str(server.REPO.parent))), ("root", dict(agentRole="qa")),
            ("d", dict(id="other")), ("d", dict(parentThreadId="other")),
            ("d", dict(agentRole=None)), ("d", dict(cwd=str(server.REPO.parent))),
        ]:
            threads = {"root": root.copy(), "d": child.copy()}
            threads[key].update(changes)
            with self.subTest(key=key, changes=changes), self.assertRaises(ValueError):
                server.snapshot("root", threads.__getitem__)

    def test_public_fields_only_and_no_discovery_from_other_items(self):
        root = thread(
            "root",
            dict(type="userMessage", id="a", content=[
                dict(type="text", text="Verificar\nOPENAI_API_KEY=hidden\n/home/hidden/doc"),
                dict(type="image", url="hidden"),
            ]),
            dict(type="plan", id="b", text="Plan\n--token hidden\n" + r"C:\Users\hidden user\project"),
            dict(type="agentMessage", id="c", text="Update\nBearer hidden\nsk-hidden"),
            dict(type="commandExecution", id="d", command="hidden", aggregatedOutput="hidden"),
            dict(type="functionCallOutput", id="e", output="hidden"),
            dict(type="reasoning", id="f", summary="hidden", content="hidden"),
            dict(type="future", id="g", agentThreadId="hidden", text="hidden"),
            dict(type="collabAgentToolCall", tool="wait", id="h", receiverThreadIds=["hidden"],
                 prompt="hidden", agentsStates={"hidden": "hidden"}),
            status="inProgress",
        )
        read = Mock(return_value=root)
        events = server.snapshot("root", read)["events"]
        read.assert_called_once_with("root")
        self.assertNotIn("hidden", json.dumps(events))
        self.assertEqual([e["type"] for e in events],
                         ["start", "task", "plan", "message", "action", "action"])
        self.assertIsNone(events[1]["at"])
        self.assertIn("Verificar", events[1]["text"])

    def test_unloaded_open_turn_is_not_a_confirmed_interruption(self):
        root = thread("root", status="interrupted")
        root["status"] = {"type": "notLoaded"}
        root["turns"][0]["completedAt"] = None
        self.assertEqual([e["type"] for e in server.snapshot("root", lambda _: root)["events"]],
                         ["unconfirmed"])
        root["turns"][0]["completedAt"] = 3
        self.assertEqual(server.snapshot("root", lambda _: root)["events"][-1]["type"], "interrupted")

    def test_parent_interruption_precedes_later_child_result(self):
        start = dict(type="subAgentActivity", kind="started", agentThreadId="child",
                     id="start", startedAtMs=1500)
        root = thread("main", start, dict(start, kind="completed", id="done", startedAtMs=15020),
                      status="interrupted")
        child = thread("child", dict(type="agentMessage", text="OK", id="result",
                                     phase="final_answer", startedAtMs=14500),
                       parent="main", role="developer")
        child["turns"][0].update(startedAt=2, completedAt=15)
        events = server.snapshot("main", {"main": root, "child": child}.__getitem__)["events"]
        self.assertEqual([e["at"] for e in events], [1000, 1500, 2000, 3000, 14500, 15000, 15020])
        self.assertEqual(events[3]["type"], "interrupted")

    def test_interruption_follows_parent_message_before_late_child_result(self):
        message = dict(type="agentMessage", id="msg", text="Aguardando", startedAtMs=3200)
        join = dict(type="subAgentActivity", kind="completed", agentThreadId="child",
                    id="done", startedAtMs=15030)
        root = thread("main", message, join, status="interrupted")
        child = thread("child", dict(type="agentMessage", id="result", text="OK",
                                     phase="final_answer", startedAtMs=15020),
                       parent="main", role="developer")
        child["turns"][0].update(startedAt=2, completedAt=15)
        events = server.snapshot("main", {"main": root, "child": child}.__getitem__)["events"]
        self.assertEqual([(e["type"], e["at"]) for e in events
                          if e["type"] in ("message", "interrupted", "result")],
                         [("message", 3200), ("interrupted", 3000), ("result", 15020)])

    def test_end_does_not_precede_result_in_same_second(self):
        root = thread("root", dict(type="agentMessage", id="r", text="PASS",
                                   phase="final_answer", startedAtMs=3500))
        self.assertEqual([e["type"] for e in server.snapshot("root", lambda _: root)["events"]],
                         ["start", "result", "completed"])

    def test_terminal_turns_without_clocks(self):
        for status in ("failed", "interrupted"):
            root = thread("root", status=status)
            root["turns"][0].update(startedAt=None, completedAt=None, error={"message": "hidden"})
            events = server.snapshot("root", lambda _: root)["events"]
            self.assertEqual([e["type"] for e in events], ["start", status])
            self.assertEqual([e["at"] for e in events], [None, None])
            self.assertNotIn("hidden", json.dumps(events))

    @patch.object(server, "TIMEOUT", 0.01)
    def test_busy_or_silent_transport_times_out(self):
        observer = server.Observer("root")
        with observer.lock, self.assertRaises(TimeoutError):
            observer.state()
        observer.process = Mock()
        observer.replies = server.Queue()
        with self.assertRaises(TimeoutError):
            observer.state()
        self.assertIsNone(observer.process)
        self.assertFalse(observer.lock.locked())

    @patch.object(server.shutil, "which", return_value="launcher with spaces.cmd")
    @patch.object(server.subprocess, "Popen")
    def test_transport_reads_only_and_reports_eof(self, popen, which):
        replies = [{"id": 1, "result": {}}, {"method": "notice"},
                   {"id": 2, "result": {"thread": thread("root")}}]
        process = popen.return_value
        process.stdin = io.BytesIO()
        process.stdout = io.BytesIO(b"".join(json.dumps(r).encode() + b"\n" for r in replies))
        observer = server.Observer("root")
        self.assertEqual(observer.state()["mode"], "live")
        calls = [json.loads(line) for line in process.stdin.getvalue().splitlines()]
        self.assertEqual([r["method"] for r in calls], ["initialize", "initialized", "thread/read"])
        self.assertTrue(calls[0]["params"]["capabilities"]["experimentalApi"])
        self.assertEqual(calls[2]["params"], {"threadId": "root", "includeTurns": True})
        self.assertEqual(popen.call_args.args[0], [which.return_value, "app-server", "--listen", "stdio://"])
        self.assertEqual(popen.call_args.kwargs["cwd"], server.REPO)
        with self.assertRaises(ConnectionError):
            observer.state()
        self.assertIsNone(observer.process)


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.http.state = Mock(return_value=server.DEMO)
        self.addCleanup(self.http.server_close)
        Thread(target=self.http.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.http.shutdown)

    def request(self, path, status, headers=None, method="GET"):
        connection = HTTPConnection(*self.http.server_address, timeout=3)
        try:
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            self.assertEqual(response.status, status)
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.read()
        finally:
            connection.close()

    def test_demo_and_disconnect(self):
        origin = f"http://127.0.0.1:{self.http.server_port}"
        body = self.request("/api/state", 200, {"Origin": origin})
        self.assertEqual(json.loads(body), {"mode": "demo", "runId": "demo", "events": []})
        self.http.state.side_effect = TimeoutError("hidden")
        self.assertEqual(self.request("/api/state", 503), b"")

    def test_block_untrusted_requests_and_traversal(self):
        for headers in ({"Host": "external.invalid"}, {"Origin": "null"},
                        {"Origin": "https://external.invalid"}):
            self.request("/api/state", 403, headers)
        self.request("/api/state", 403, method="POST")
        for path in ("/../server.py", "/%2e%2e/server.py", r"/..\server.py", "/C:/file", "/.env"):
            self.request(path, 404)
        self.http.state.assert_not_called()

    def test_project_endpoint_requires_control_key_and_same_origin(self):
        origin = f"http://127.0.0.1:{self.http.server_port}"
        headers = {"Origin": origin, "Content-Type": "application/json"}
        self.request("/api/project", 405, headers, "POST")
        self.http.controller = Mock()
        self.http.key = "local-test"
        self.request("/api/project", 403, headers, "POST")
        headers["X-Studio-Key"] = self.http.key
        self.request("/api/project", 403, {**headers, "Origin": "null"}, "POST")
        self.http.controller.project.assert_not_called()

    def test_controls_require_private_launch_and_same_origin(self):
        server_instance = self.http
        origin = f"http://127.0.0.1:{server_instance.server_port}"
        headers = {"Origin": origin, "Content-Type": "application/json", "X-Studio-Key": "local-test"}

        def post(status, changes=None, body=None):
            conn = HTTPConnection(*server_instance.server_address, timeout=3)
            try:
                h = {k:v for k,v in {**headers, **(changes or {})}.items() if v is not None}
                conn.request("POST", "/api/control", body or '{"action":"interrupt","version":"1"}', h)
                response = conn.getresponse()
                self.assertEqual(response.status, status)
                self.assertEqual(response.read(), b"")
            finally:
                conn.close()

        post(405)  # Both observer and demo omit the controller.
        server_instance.controller = Mock()
        server_instance.key = "local-test"
        self.request("/api/state", 403)
        self.request("/api/state", 200, headers)
        for change in [{"Origin": None}, {"Origin": "http://other.invalid"},
                       {"X-Studio-Key": "old"}, {"X-Studio-Key": None},
                       {"Sec-Fetch-Site": "cross-site"}, {"Host": "localhost"}]:
            post(403, change)
        post(415, {"Content-Type": "text/plain"})
        post(400, body='{"action":"exec","command":"no"}')
        post(400, body='{"action":"interrupt","threadId":"foreign","version":"1"}')
        server_instance.controller.action.assert_not_called()
        post(204)
        server_instance.controller.action.assert_called_once_with({"action":"interrupt","version":"1"})
        server_instance.controller.action.side_effect = RuntimeError("private")
        post(409)

    def test_static_files_scoped_to_dist(self):
        with patch.object(server, "DIST", server.REPO / "docs"):
            self.assertEqual(self.request("/models.md", 200), (server.DIST / "models.md").read_bytes())
            self.request("/../README.md", 404)


if __name__ == "__main__":
    unittest.main()
