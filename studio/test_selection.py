"""Project handoff tests. No real launch, config change or model call."""
from copy import deepcopy
from pathlib import Path
from threading import Event, Thread
import unittest
from unittest.mock import patch
from uuid import uuid4

if __package__:
    from . import control, selection
    from .test_control import Pipe
else:
    import control
    import selection
    from test_control import Pipe


def configuration(repo):
    return dict(config={"model": "fixture", "projects": {str(repo): {"trust_level": "trusted"}}},
                layers=[{"name": {"type": "project", "dotCodexFolder": str(repo / ".codex")}}])


def started(repo):
    return dict(cwd=str(repo), runtimeWorkspaceRoots=[str(repo)], approvalPolicy="on-request",
                approvalsReviewer="user", model="fixture", multiAgentMode="explicitRequestOnly",
                sandbox=dict(type="workspaceWrite", writableRoots=[], networkAccess=False,
                             excludeTmpdirEnvVar=True, excludeSlashTmp=True))


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.root = selection.REPO / "fictional repo"
        self.git = self.enterContext(patch.object(selection, "inspect_project", side_effect=lambda path: {
            "root": str(path), "branch": "main", "head": "ref", "changes": ["?? keep.txt"]}))
        self.enterContext(patch.object(selection, "catalog", return_value=[]))
        self.enterContext(patch.object(control.shutil, "which", return_value="codex"))
        self.enterContext(patch.object(control.subprocess, "Popen", side_effect=self.launch))
        self.config = configuration
        self.result = started
        self.pipes = []
        self.studio = selection.ProjectControl()
        self.addCleanup(self.studio.close)

    def launch(self, *args, **kwargs):
        pipe = Pipe()
        self.pipes.append(pipe)

        def config(rpc, result):
            repo = Path(pipe.params("config/read")[-1]["cwd"])
            pipe.emit(id=rpc, result=self.config(repo))

        def start(rpc, result):
            cwd = pipe.params("thread/start")[-1]["cwd"]
            pipe.root.update(cwd=cwd)
            result.update(self.result(Path(cwd)))
            pipe.emit(id=rpc, result=result)

        pipe.hooks.update({"config/read": config, "thread/start": start,
                           "model/list": lambda rpc, _: pipe.emit(id=rpc, result=dict(
                               data=[dict(id="fixture", isDefault=True)]))})
        return pipe.process

    def project(self, **kwargs):
        state = self.studio.state()
        return self.studio.project(dict(runId=state["runId"], version=state["version"], **kwargs))

    def switch(self, root):
        proposal = self.project(path=str(root))
        return self.project(ticket=proposal["ticket"])

    def send(self):
        state = self.studio.state()
        body = dict(action="send", runId=state["runId"], version=state["version"],
                    requestId=str(uuid4()), text="private task")
        self.studio.action(body)
        return body

    def test_projects_get_new_threads_and_reject_stale_sends_answers_and_tickets(self):
        first = self.switch(self.root)
        pipe = self.pipes[-1]
        body = self.send()
        pipe.finish()
        self.assertTrue(self.studio.state()["events"])
        second = self.switch(self.root.parent / "B")
        self.assertNotEqual(first, second)
        self.assertEqual(self.studio.state()["events"], [])
        self.assertFalse(self.studio.state()["pending"])
        self.assertIsNone(self.studio.state()["confirmed"])
        for action in (body, dict(action="answer", runId=first["runId"], id="old", decision="accept"),
                       dict(action="interrupt", runId=first["runId"], version=self.studio.state()["version"])):
            with self.assertRaises(RuntimeError):
                self.studio.action(action)
        with self.assertRaises(RuntimeError):
            self.studio.project(dict(**first, version=self.studio.state()["version"], path=str(self.root)))
        self.assertFalse(self.pipes[-1].params("turn/start"))
        params = pipe.params("thread/start")[0]
        self.assertEqual(params["cwd"], str(self.root))
        self.assertEqual(set(params["config"]["agents"]), {"developer", "qa"})
        self.assertFalse(params["allowProviderModelFallback"])

    def test_default_checkout_stays_lazy_and_uses_native_roles(self):
        self.assertFalse(self.pipes)
        self.send()
        params = self.pipes[0].params("thread/start")[0]
        self.assertEqual(params["cwd"], str(selection.REPO))
        self.assertNotIn("agents", params["config"])
        self.assertEqual(self.studio.state()["phase"], "running")

    def test_slow_read_fences_project_and_send_until_verified_recovery(self):
        first = self.switch(self.root)
        body = self.send()
        pipe = self.pipes[-1]
        pipe.finish()
        before = self.studio.state()
        self.assertTrue(before["canSwitch"])
        reads = len(pipe.params("thread/read"))
        issued, release, returned = Event(), Event(), Event()
        delayed, concurrent = {}, {}

        def hold(rpc, result):
            delayed.update(id=rpc, result={"thread": dict(result["thread"], cwd=str(self.root.parent / "B"))})
            issued.set()
            release.wait(3)

        def poll():
            concurrent.update(self.studio.state())
            returned.set()

        pipe.hooks["thread/read"] = hold
        with patch.object(control, "REFRESH_TIMEOUT", 0.05):
            read = Thread(target=self.studio.state)
            second_poll = Thread(target=poll)
            read.start()
            try:
                self.assertTrue(issued.wait(2))
                second_poll.start()
                self.assertTrue(returned.wait(2))
            finally:
                release.set()
                read.join(3)
                if second_poll.ident is not None:
                    second_poll.join(3)
            self.assertFalse(read.is_alive())
            self.assertEqual(concurrent["runId"], first["runId"])
            self.assertEqual(concurrent["project"], before["project"])
            self.assertTrue(concurrent["refreshStale"])
            stale = self.studio.state()
            self.assertTrue(stale["refreshStale"])
            self.assertFalse(stale["canSend"])
            self.assertFalse(stale["canSwitch"])
            self.git.reset_mock()
            with self.assertRaises(RuntimeError):
                self.studio.project(dict(runId=stale["runId"], version=stale["version"],
                                         path=str(self.root.parent / "B")))
            self.git.assert_not_called()
            with self.assertRaises(RuntimeError):
                self.studio.action(dict(body, version=stale["version"], requestId=str(uuid4())))
        self.assertEqual(len(pipe.params("thread/read")), reads + 1)
        pipe.emit(**delayed)
        wrong_checkout = self.studio.state()
        self.assertTrue(wrong_checkout["refreshStale"])
        self.assertEqual(wrong_checkout["events"], before["events"])
        self.assertEqual(wrong_checkout["project"], before["project"])
        del pipe.hooks["thread/read"]
        self.assertTrue(self.studio.state()["canSwitch"])
        second = self.switch(self.root.parent / "B")
        self.assertNotEqual(first, second)
        self.assertEqual(self.studio.state()["events"], [])
        self.assertEqual(len(pipe.params("turn/start")), 1)
        self.assertFalse(self.pipes[-1].params("turn/start"))

    def test_role_toml_accepts_optional_reasoning_effort(self):
        def role(path, encoding):
            return (f'name = "{path.stem}"\ndescription = "test"\n'
                    'developer_instructions = "test"\nmodel_reasoning_effort = "high"\n')

        with patch.object(Path, "read_text", autospec=True, side_effect=role):
            self.assertIn("runId", self.switch(self.root))
        params = self.pipes[-1].params("thread/start")[0]
        for name in ("developer", "qa"):
            source = selection.REPO / ".codex/agents" / f"{name}.toml"
            self.assertEqual(params["config"]["agents"][name]["config_file"], str(source))
        self.assertNotIn("model_reasoning_effort", params["config"])

    def test_invalid_role_fields_still_block_start(self):
        for field in ('model_reasoning_effort = " "', 'model_reasoning_effort = 1', 'unknown = "high"'):
            def role(path, encoding):
                return (f'name = "{path.stem}"\ndescription = "test"\n'
                        f'developer_instructions = "test"\n{field}\n')

            with self.subTest(field=field), patch.object(Path, "read_text", autospec=True, side_effect=role):
                self.assertIn("pending", self.project(path=str(self.root)))
        self.assertFalse(any(p.params("thread/start") for p in self.pipes))

    def test_untrusted_disabled_local_config_or_unknown_model_does_not_start(self):
        for bad in ({"projects": {}}, {"model": "other"}, {"agents": {"enabled": False}},
                    {"sandbox_mode": "read-only"}, {"approval_policy": "never"}):
            self.config = lambda repo: {**configuration(repo), "config": {**configuration(repo)["config"], **bad}}
            self.assertIn("pending", self.project(path=str(self.root)))
        self.config = lambda repo: {**configuration(repo), "layers": [
            {"name": {"type": "project"}, "disabledReason": "not trusted"}]}
        self.assertIn("pending", self.project(path=str(self.root)))
        self.assertFalse(any(p.params("thread/start") for p in self.pipes))

    def test_recheck_trust_and_git_at_confirmation(self):
        token = self.project(path=str(self.root))["ticket"]
        self.config = lambda repo: dict(config={}, layers=[])
        self.assertIn("pending", self.project(ticket=token))
        self.config = configuration
        token = self.project(path=str(self.root))["ticket"]
        self.git.side_effect = lambda path: {"root": path, "branch": "other"}
        with self.assertRaises(RuntimeError):
            self.project(ticket=token)
        self.assertFalse(any(p.params("thread/start") for p in self.pipes))

    def test_permissions_and_model_are_checked_before_any_turn(self):
        previous = self.studio.state()["runId"]
        for field in ({"model": "unexpected"}, {"runtimeWorkspaceRoots": []},
                      {"approvalsReviewer": "auto_review"}, {"sandbox": {"type": "dangerFullAccess"}},
                      {"sandbox": {**started(self.root)["sandbox"], "writableRoots": ["external"]}},
                      {"sandbox": {**started(self.root)["sandbox"], "networkAccess": True}}):
            self.result = lambda repo: {**started(repo), **field}
            self.assertIn("pending", self.switch(self.root))
            self.assertEqual(self.studio.state()["runId"], previous)
            self.assertFalse(self.pipes[-1].params("turn/start"))

    def test_pending_approval_interruption_and_uncertain_or_running_children_block_switch(self):
        self.switch(self.root)
        self.send()
        pipe = self.pipes[-1]
        with self.assertRaises(RuntimeError):
            self.project(path=str(self.root))
        pipe.request(4, command="git status", cwd=str(self.root))
        self.assertEqual(self.studio.state()["phase"], "waiting")
        with self.assertRaises(RuntimeError):
            self.project(path=str(self.root))
        child = pipe.child()
        child["cwd"] = str(self.root)
        pipe.finish("interrupted")
        for status, runtime in (("inProgress", "active"), ("interrupted", "notLoaded"),
                                ("completed", "active"), ("unknown", "idle")):
            child["turns"][0]["status"] = status
            child["status"] = {"type": runtime}
            self.assertFalse(self.studio.state()["canSwitch"])
            with self.assertRaises(RuntimeError):
                self.project(path=str(self.root))
        child["turns"][0].update(status="completed", completedAt=12)
        child["status"] = {"type": "idle"}
        self.assertTrue(self.studio.state()["canSwitch"])
        child["cwd"] = str(selection.REPO)
        self.assertFalse(self.studio.state()["canSwitch"])

    def test_unresolved_request_blocks_even_without_visible_pending_items(self):
        self.studio.current.requests["hidden"] = ("rpc", ("other", "t", "item"), {}, {})
        self.assertFalse(self.studio.state()["canSwitch"])
        with self.assertRaises(RuntimeError):
            self.project(path=str(self.root))

    def interrupted_with_idle_child(self):
        self.switch(self.root)
        self.send()
        pipe = self.pipes[-1]
        child = pipe.child()
        child.update(cwd=str(self.root), status={"type": "idle"})
        child["turns"][0].update(status="completed", completedAt=12)
        pipe.finish("interrupted")
        return pipe, child

    def assert_descendant_blocks_switch(self, pipe):
        state = self.studio.state()
        self.assertEqual(state["phase"], "interrupted")
        self.assertFalse(state["canSwitch"])
        self.git.reset_mock()
        with self.assertRaises(RuntimeError):
            self.project(path=str(self.root.parent / "B"))
        self.git.assert_not_called()
        self.assertEqual({p["threadId"] for p in pipe.params("thread/read")},
                         {"private-root", "private-child"})

    def test_late_idle_child_snapshot_cannot_unfence_send_or_switch(self):
        pipe, child = self.interrupted_with_idle_child()
        before = self.studio.state()
        self.assertTrue(before["canSend"])
        self.assertTrue(before["canSwitch"])
        delayed = {}
        idle = deepcopy(child)

        def read(rpc, result):
            if result["thread"]["id"] == child["id"]:
                if not delayed:
                    delayed.update(id=rpc, result={"thread": idle})
                    return
                result = {"thread": idle}
            pipe.emit(id=rpc, result=result)

        pipe.hooks["thread/read"] = read
        with patch.object(control, "REFRESH_TIMEOUT", 0.05):
            self.assertTrue(self.studio.state()["refreshStale"])
        started = dict(id="next-child-turn", status="inProgress", items=[])
        child["turns"].append(started)
        child["status"]["type"] = "active"
        pipe.emit(method="turn/started", params=dict(threadId=child["id"], turn=started))
        pipe.emit(**delayed)

        state = self.studio.state()
        self.assertTrue(state["refreshStale"])
        self.assertFalse(state["canSend"])
        self.assertFalse(state["canSwitch"])
        self.assertEqual(state["events"], before["events"])
        self.git.reset_mock()
        with self.assertRaises(RuntimeError):
            self.project(path=str(self.root.parent / "B"))
        self.git.assert_not_called()
        with self.assertRaises(RuntimeError):
            self.send()
        self.assertEqual(len(pipe.params("turn/start")), 1)

        del pipe.hooks["thread/read"]
        active = self.studio.state()
        self.assertFalse(active["refreshStale"])
        self.assertFalse(active["canSend"])
        self.assertFalse(active["canSwitch"])
        started.update(status="completed", completedAt=14)
        child["status"]["type"] = "idle"
        self.assertTrue(self.studio.state()["canSwitch"])

    def test_unowned_turn_started_does_not_fence_or_discover_a_thread(self):
        pipe, _ = self.interrupted_with_idle_child()
        before = self.studio.state()
        pipe.emit(method="turn/started", params={"threadId": "unowned", "turn": {
            "id": "unowned-turn", "status": "inProgress"}})
        after = self.studio.state()
        self.assertEqual(after, before)
        self.assertTrue(after["canSend"])
        self.assertTrue(after["canSwitch"])
        self.assertEqual({p["threadId"] for p in pipe.params("thread/read")},
                         {"private-root", "private-child"})

    def test_child_activity_after_parent_interruption_blocks_switch(self):
        pipe, child = self.interrupted_with_idle_child()
        child["turns"][0]["items"].append(dict(
            id="activity", type="subAgentActivity", kind="started", agentThreadId="grandchild"))
        self.assert_descendant_blocks_switch(pipe)
        child["turns"][0]["items"].clear()
        self.assert_descendant_blocks_switch(pipe)

    def test_spawn_in_earlier_child_turn_blocks_switch_without_receiver_id(self):
        pipe, child = self.interrupted_with_idle_child()
        child["turns"][0]["items"].append(dict(
            id="spawn", type="collabAgentToolCall", tool="spawnAgent", status="completed"))
        child["turns"].append(dict(id="later", status="completed", completedAt=13, items=[]))
        self.assert_descendant_blocks_switch(pipe)

    def test_descendant_notification_before_child_discovery_blocks_switch(self):
        pipe, child = self.interrupted_with_idle_child()
        pipe.emit(method="thread/started", params={"thread": {
            "id": "grandchild", "parentThreadId": child["id"]}})
        self.assert_descendant_blocks_switch(pipe)

    def test_only_notifications_linked_to_a_child_block_switch(self):
        pipe, child = self.interrupted_with_idle_child()
        pipe.emit(method="thread/started", params={"thread": {
            "id": "unrelated", "parentThreadId": "foreign"}})
        self.assertTrue(self.studio.state()["canSwitch"])
        pipe.emit(method="thread/started", params={"thread": {
            "id": "grandchild", "parentThreadId": child["id"]}})
        self.assert_descendant_blocks_switch(pipe)
