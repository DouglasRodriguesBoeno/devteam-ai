"""Local DevTeam AI Studio adapter. Choose --control, --demo or --thread UUID."""

import argparse
import hashlib
import json
import mimetypes
import re
import secrets
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread
from time import monotonic
from uuid import UUID

DIST = Path(__file__).resolve().parent / "dist"
REPO = DIST.parent.parent
ADDRESS = ("127.0.0.1", 4317)
TIMEOUT = 10
DEMO = {"mode": "demo", "runId": "demo", "events": []}
ACTIONS = {
    "commandExecution", "fileChange", "webSearch", "imageView", "imageGeneration",
    "mcpToolCall", "dynamicToolCall", "collabAgentToolCall", "contextCompaction",
    "enteredReviewMode", "exitedReviewMode", "sleep",
}
# Only public text fields reach this filter. Never serialize whole items or RPC errors.
PRIVATE = re.compile(
    r"-----BEGIN [^-\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\n]*PRIVATE KEY-----|\Z)"
    r"|(?:authorization|cookie|(?:api|secret|private|access|secret[_ -]?access)[_ -]?key"
    r"(?:[_ -]?id)?|password|passwd|senha|token|secret|credential)s?"
    r"""['"]?\s*[:=]\s*[^\r\n]+"""
    r"|\b(?:bearer|basic)\s+\S+|\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|eyJ)[\w.-]+"
    r"|--(?:api-key|password|token|secret|(?:aws-)?(?:secret-)?access-key(?:-id)?)\s+[^\r\n]+"
    r"|\b\w+://[^\s/]+@[^\s]+"
    # Preserve only the exact public guide markup mistaken for local paths.
    r"|(?P<public>(?-i:`/status`|\(http://127\.0\.0\.1:4317\)"
    r"|\(\.\./README\.md#2-start-an-agent-session\)))"
    r"""|(?:file:/+|[a-z]:[\\/]|\\\\|~[/\\]|(?<![\w:/])/(?!/))[^'"\r\n\x60]*""",
    re.IGNORECASE,
)


def public(value):
    if not isinstance(value, str):
        return None
    return PRIVATE.sub(lambda match: match.group("public") or "[…]", value)


def alias(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:24]


def visible(moderation):
    if moderation is None:
        return True
    if not isinstance(moderation, dict) or not isinstance(moderation.get("moderated"), bool):
        return False
    display = moderation.get("display")
    if display is None:
        return moderation.get("moderated") is False
    return (isinstance(display, dict) and display.get("mode") == "show"
            and type(display.get("version")) is int and display["version"] == 1
            and display.get("trustedContacts") in ("check", "skip"))


def item_event(item, role, children):
    kind = item["type"]
    event = {"source": f"item/{kind}"}
    if kind == "userMessage":
        text = "\n".join(c["text"] for c in item["content"] if c["type"] == "text")
        if not text:
            return
        event.update(type="task", text=public(text))
    elif kind == "plan":
        event.update(type="plan", text=public(item["text"]))
    elif kind == "agentMessage":
        if not visible(item.get("moderation")):
            return
        final = item.get("phase") == "final_answer"
        event.update(type="result" if final else "message", text=public(item["text"]))
        if final and role != "orchestrator":
            event["target"] = "orchestrator"
    elif kind == "subAgentActivity":
        child = children.get(item.get("agentThreadId"))
        activity = item.get("kind")
        if not child or activity not in ("started", "interacted", "completed", "interrupted"):
            return
        event.update(type="action", source=f"item/{kind}/{activity}", text=activity)
        if activity in ("started", "interacted"):
            event["target"] = child["agentRole"]
            event["_open"] = alias(child["id"])
        else:
            event["_join"] = alias(child["id"])
    elif kind in ACTIONS:
        event.update(type="action", text=kind)
        status = item.get("status")
        if status in ("inProgress", "completed", "failed", "interrupted", "declined"):
            event["status"] = status
        if kind == "dynamicToolCall" and item.get("success") is False:
            event["status"] = "failed"
        if kind == "collabAgentToolCall":
            tool = item.get("tool")
            if tool in ("spawnAgent", "sendInput", "sendMessage", "followupTask",
                        "resumeAgent", "wait", "closeAgent", "interruptAgent", "listAgents"):
                event["text"] = tool
            receivers = item.get("receiverThreadIds", [])
            if (status == "completed" and tool in ("sendInput", "sendMessage", "followupTask")
                    and len(receivers) == 1):
                if receivers[0] in children:
                    event["target"] = children[receivers[0]]["agentRole"]
                    event["_open"] = alias(receivers[0])
    else:
        return
    at = item.get("startedAtMs")
    event["at"] = at if at is not None else item.get("completedAtMs")
    return event


def events_for(thread, children):
    role = thread.get("agentRole") or "orchestrator"
    session = alias(thread["id"])
    parent = thread.get("parentThreadId")
    base = dict(role=role, session=session, parent=alias(parent) if parent else None,
                name=public(thread.get("agentNickname")))
    for turn in thread["turns"]:
        key = (session, turn["id"])
        start = turn.get("startedAt")
        # 0.172.0 reconstructs an open turn from another process as interrupted
        # without an end time. Neither activity nor interruption is confirmed.
        provisional = (thread.get("status", {}).get("type") == "notLoaded"
                       and turn["status"] == "interrupted" and turn.get("completedAt") is None)
        yield dict(base, id=alias(*key, "start"), type="unconfirmed" if provisional else "start",
                   source="turn/started", at=start * 1000 if start is not None else None)
        for item in turn["items"]:
            event = item_event(item, role, children)
            if event:
                yield dict(base, id=alias(*key, "item", item["id"]), **event)
        status = turn["status"]
        if not provisional and status in ("completed", "failed", "interrupted"):
            end = turn.get("completedAt")
            yield dict(base, id=alias(*key, "end"), type=status, source="turn/completed",
                       at=end * 1000 if end is not None else None)


def ordered_events(root, children):
    parent = {e["id"]: e for e in events_for(root, children)}
    pending = {alias(key): events_for(child, {}) for key, child in children.items()}
    events = {}
    clocks = {}
    starts = {}
    order = {}

    def add(event, floor=0):
        # Turn clocks have second precision. Keep source order within a session
        # even for missing or rounded timestamps. Never change the reported at.
        key = event["session"]
        at = event["at"] if event["at"] is not None else starts.get(key, 0)
        clocks[key] = max(clocks.get(key, 0), at, floor)
        # Codex may append a child's completion to an already interrupted
        # parent turn. Keep the actual interruption before those later events,
        # allowing one second of rounding for the parent's own final items.
        interrupted_earlier = (event["type"] == "interrupted" and event["at"] is not None
                               and clocks[key] >= at + 1000)
        order[event["id"]] = at + 999 if interrupted_earlier else clocks[key]
        events[event["id"]] = event

    for event in parent.values():
        # Each completion joins one child turn. A later correction in the
        # same child session must wait for its own completion marker.
        join = event.pop("_join", None)
        if join:
            for child_event in pending[join]:
                add(child_event)
                if child_event["source"] == "turn/completed":
                    break
            starts.pop(join, None)
        opened = event.pop("_open", None)
        add(event, clocks.get(join, 0))
        if opened:
            starts.setdefault(opened, clocks[event["session"]])
    for remaining in pending.values():
        for event in remaining:
            add(event)
    return sorted(events.values(), key=lambda e: order[e["id"]])


def snapshot(root_id, read, repo=REPO):
    root = read(root_id)
    if (root["id"] != root_id or root.get("parentThreadId") or root.get("agentRole")
            or Path(root["cwd"]).resolve() != repo):
        raise ValueError("Invalid root")
    children = {}
    for turn in root["turns"]:
        for item in turn["items"]:
            if item["type"] != "subAgentActivity":
                continue
            child_id = item.get("agentThreadId")
            if not child_id or child_id == root_id or child_id in children:
                continue
            child = read(child_id)
            if (child["id"] != child_id or child.get("parentThreadId") != root_id
                    or child.get("agentRole") not in ("developer", "qa")
                    or Path(child["cwd"]).resolve() != repo):
                raise ValueError("Invalid child")
            children[child_id] = child

    return {"mode": "live", "runId": alias(root_id), "events": ordered_events(root, children)}


def receive(stream, replies):
    try:
        with stream:
            for line in stream:
                message = json.loads(line)
                if "id" in message and "method" not in message:
                    replies.put(message)
    except (ValueError, OSError):
        pass
    finally:
        replies.put(None)


class Observer:
    def __init__(self, root_id):
        self.root_id = root_id
        self.lock = Lock()
        self.process = None
        self.sequence = 0

    def close(self):
        if self.process:
            process, self.process = self.process, None
            try:
                process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def call(self, method, params, notify=False):
        request = {"method": method, "params": params}
        if not notify:
            self.sequence += 1
            request["id"] = self.sequence
        self.process.stdin.write(json.dumps(request).encode() + b"\n")
        self.process.stdin.flush()
        if not notify:
            try:
                reply = self.replies.get(timeout=max(0, self.deadline - monotonic()))
            except Empty:
                raise TimeoutError from None
            if not reply or reply["id"] != self.sequence or "result" not in reply:
                raise ConnectionError
            return reply["result"]

    def read(self, thread_id):
        return self.call("thread/read", {"threadId": thread_id, "includeTurns": True})["thread"]

    def state(self):
        if not self.lock.acquire(timeout=TIMEOUT):
            raise TimeoutError
        try:
            self.deadline = monotonic() + TIMEOUT
            if not self.process:
                codex = shutil.which("codex")
                if not codex:
                    raise FileNotFoundError
                self.process = subprocess.Popen(
                    [codex, "app-server", "--listen", "stdio://"], cwd=REPO,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                self.replies = Queue()
                Thread(target=receive, args=(self.process.stdout, self.replies), daemon=True).start()
                self.call("initialize", {
                    "clientInfo": {"name": "devteam_studio", "version": "0.1.0"},
                    "capabilities": {"experimentalApi": True},
                })
                self.call("initialized", {}, notify=True)
            return snapshot(self.root_id, self.read)
        except Exception:
            self.close()
            raise
        finally:
            self.lock.release()


class Handler(BaseHTTPRequestHandler):
    timeout = TIMEOUT

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def reply(self, status, body=b"", mime="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def same_site(self, *, writing=False):
        host = f"127.0.0.1:{self.server.server_port}"
        origins = self.headers.get_all("Origin", [])
        return (self.headers.get_all("Host") == [host]
                and (origins == ["http://" + host] or (not writing and not origins))
                and self.headers.get_all("Sec-Fetch-Site", []) in ([], ["same-origin"], ["none"]))

    def authorized(self):
        keys = self.headers.get_all("X-Studio-Key", [])
        return (len(keys) == 1 and keys[0].isascii()
                and secrets.compare_digest(keys[0], self.server.key))

    def do_POST(self):
        if not self.same_site(writing=True):
            return self.reply(403)
        if self.path not in ("/api/control", "/api/project") or not hasattr(self.server, "controller"):
            return self.reply(405)
        if not self.authorized():
            return self.reply(403)
        if (self.headers.get_all("Content-Type") != ["application/json"]
                or "Transfer-Encoding" in self.headers):
            return self.reply(415)
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[1-9][0-9]{0,4}", lengths[0]):
            return self.reply(400)
        if int(lengths[0]) > 65536:
            return self.reply(413)
        try:
            body = json.loads(self.rfile.read(int(lengths[0])).decode("utf-8"))
            if not isinstance(body, dict):
                return self.reply(400)
            if self.path == "/api/project":
                result = self.server.controller.project(body)
                return self.reply(200, json.dumps(result).encode(), "application/json")
            shapes = ({"action", "version", "requestId", "text"},
                      {"action", "version"}, {"action", "id", "decision"},
                      {"action", "id", "answers"})
            if set(body) - {"runId"} not in shapes or body.get("action") not in ("send", "answer", "interrupt"):
                return self.reply(400)
            self.server.controller.action(body)
        except (TypeError, ValueError, RecursionError):
            return self.reply(400)
        except RuntimeError:
            return self.reply(409)
        except Exception:
            return self.reply(503)
        return self.reply(204)

    def do_GET(self):
        if not self.same_site():
            return self.reply(403)
        path = self.path.partition("?")[0]
        if path == "/api/state":
            if hasattr(self.server, "controller") and not self.authorized():
                return self.reply(403)
            try:
                data = json.dumps(self.server.state(), allow_nan=False).encode()
            except Exception:
                return self.reply(503)
            return self.reply(200, data, "application/json")
        if path == "/":
            path = "/index.html"
        if not re.fullmatch(r"(/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*)+", path):
            return self.reply(404)
        try:
            dist = getattr(self.server, "dist", DIST)
            asset = (dist / path[1:]).resolve(strict=True)
            if not asset.is_relative_to(dist) or not asset.is_file():
                return self.reply(404)
            data = asset.read_bytes()
        except (OSError, RuntimeError):
            return self.reply(404)
        mime = mimetypes.guess_type(asset.name)[0] or "application/octet-stream"
        self.reply(200, data, mime)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--control", action="store_true", help="Start one Studio-owned conversation")
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--thread", type=UUID)
    parser.add_argument("--port", type=int, default=ADDRESS[1])
    parser.add_argument("--preview", action="store_true", help="Serve the separate dist-preview build")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Invalid port")
    with ThreadingHTTPServer((ADDRESS[0], args.port), Handler) as server:
        server.dist = DIST.with_name("dist-preview") if args.preview else DIST
        url = f"http://{ADDRESS[0]}:{server.server_port}"
        if args.control:
            if __package__:
                from .selection import ProjectControl
            else:
                from selection import ProjectControl
            observer = server.controller = ProjectControl()
            server.key = secrets.token_urlsafe(32)
            # Only the browser fragment carries this per-launch capability.
            url += "/#control=" + server.key
        else:
            observer = None if args.demo else Observer(str(args.thread))
        server.state = observer.state if observer else lambda: DEMO
        print(url, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if observer:
                observer.close()


if __name__ == "__main__":
    main()
