"""Authenticated project handoff. Only an already trusted checkout can start a thread."""

import json
from pathlib import Path
import secrets
from threading import Lock
import tomllib

if __package__:
    from .control import Controller, REPO
    from .projects import inspect_project
else:
    from control import Controller, REPO
    from projects import inspect_project


class Pending(Exception):
    """Safe instructions for the local operator, never a raw RPC error."""


def catalog():
    """Reuse only opt-in labels and paths. Never interpret registry commands."""
    try:
        data = json.loads((REPO / "projects/registry.local.json").read_text(encoding="utf-8"))
        if data["schema_version"] == 1:
            return [dict(id=p["id"], path=p["path"]) for p in data["projects"]
                    if isinstance(p["id"], str) and isinstance(p["path"], str)]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return []


def session_options(client, repo):
    report = client.call("config/read", {"cwd": str(repo), "includeLayers": True})
    cfg = report["config"]
    # Never ask thread/start for workspace-write on a new path. Some CLI
    # versions persist trust as a side effect even before the first turn.
    trust = [v.get("trust_level") for k, v in (cfg.get("projects") or {}).items()
             if Path(k) == repo]
    layers = [layer for layer in report["layers"] if layer["name"]["type"] == "project"]
    if (trust != ["trusted"] or any(layer.get("disabledReason") for layer in layers)
            or ((repo / ".codex/config.toml").exists() and not any(
                Path(layer["name"].get("dotCodexFolder", "")) == repo / ".codex" for layer in layers))):
        raise Pending("Confiança não confirmada. Revise a pasta e as configurações no Codex. "
                      "Se decidir confiar, autorize somente a raiz acima e verifique novamente.")
    agents = cfg.get("agents") or {}
    if (agents.get("enabled") is False or (cfg.get("features") or {}).get("multi_agent") is False
            or agents.get("max_depth") == 0 or agents.get("max_concurrent_threads_per_session") == 0):
        raise Pending("Delegação desativada. Revise agents e multi_agent no Codex.")
    if (cfg.get("sandbox_mode") not in (None, "workspace-write") or cfg.get("default_permissions")
            or cfg.get("approval_policy") not in (None, "on-request")
            or cfg.get("approvals_reviewer") not in (None, "user")):
        raise Pending("Revise as permissões do Codex. O Studio exige workspace-write e aprovação humana on-request.")
    roles = {}
    models = {}
    required = {"name", "description", "developer_instructions"}
    optional = {"model", "model_reasoning_effort"}
    for name in ("developer", "qa"):
        source = REPO / ".codex/agents" / (name + ".toml")
        role = tomllib.loads(source.read_text(encoding="utf-8"))
        if (role.get("name") != name or not required <= set(role) or set(role) - required - optional
                or any(not isinstance(value, str) or not value.strip() for value in role.values())):
            raise Pending("Revise os arquivos de papéis do DevTeam AI antes de continuar.")
        if repo != REPO:
            if name in agents or (repo / ".codex/agents" / source.name).exists():
                raise Pending("Já existe um papel " + name + " no destino. Revise o conflito no Codex.")
            roles[name] = {"description": role["description"], "config_file": str(source)}
        models[name] = role.get("model") or agents.get("default_subagent_model")

    available = set()
    default = None
    cursor = None
    for _ in range(20):
        page = client.call("model/list", {"cursor": cursor, "includeHidden": False})
        for model in page["data"]:
            available.add(model["id"])
            if model.get("isDefault"):
                default = model["id"]
        cursor = page.get("nextCursor")
        if not cursor:
            break
    main = cfg.get("model") or default
    models = {"orchestrator": main, **{r: m or main for r, m in models.items()}}
    for name, model in models.items():
        if model not in available:
            raise Pending(f"Modelo indisponível para {name}: {model or 'indefinido'}. Revise a configuração do Codex.")

    config = {"sandbox_workspace_write": {"exclude_tmpdir_env_var": True, "exclude_slash_tmp": True}}
    params = dict(cwd=str(repo), runtimeWorkspaceRoots=[str(repo)], config=config,
                  model=main, allowProviderModelFallback=False)
    if roles:
        config["agents"] = roles
        params["developerInstructions"] = ((cfg.get("developer_instructions") or "") +
            "\nVocê é o Orquestrador do DevTeam AI. Respeite as instruções do projeto. "
            "Para implementar, delegue ao developer e depois ao qa no mesmo checkout. "
            "Passe a raiz, branch, objetivo e critérios. Preserve o trabalho local. "
            "Sem commit, merge, publicação ou alteração de permissões sem autorização.")
    return params, models


def verify_session(result, repo, models):
    sandbox = result.get("sandbox", {})
    if (Path(result.get("cwd", "")).resolve() != repo
            or [Path(p).resolve() for p in result.get("runtimeWorkspaceRoots", [])] != [repo]
            or sandbox.get("type") != "workspaceWrite" or sandbox.get("writableRoots") != []
            or sandbox.get("networkAccess") is not False
            or sandbox.get("excludeTmpdirEnvVar") is not True or sandbox.get("excludeSlashTmp") is not True
            or result.get("approvalPolicy") != "on-request" or result.get("approvalsReviewer") != "user"
            or result.get("activePermissionProfile") not in (None, {"id": ":workspace", "extends": None})):
        raise Pending("Escrita restrita à raiz e aprovações não confirmadas. Revise as permissões no Codex.")
    if result.get("model") != models["orchestrator"] or result.get("multiAgentMode") not in (
            "explicitRequestOnly", "auto", "enabled"):
        raise Pending("Modelo ou delegação divergente. Confira o modelo e os agentes no Codex.")


def ready(controller, expected):
    # Called under the controller lock after refreshing.
    state = controller._state()
    if (state["version"] != expected or not state["canSend"] or controller.requests
            or controller.switch_uncertain or not controller.children.issubset(controller.roles)):
        raise RuntimeError


class ProjectControl:
    def __init__(self):
        self.gate = Lock()
        self.selected = (Controller(), {"root": str(REPO), "name": REPO.name})
        self.preview = None
        self.catalog = catalog()

    @property
    def current(self):
        return self.selected[0]

    def state(self):
        if not self.gate.acquire(blocking=False):
            # Capture the controller and its project together while a POST or
            # another poll holds the gate. No extra refresh is queued.
            current, info = self.selected
            with current.lock:
                return dict(current._state(busy=True), project=dict(info),
                            catalog=self.catalog, canSwitch=False)
        try:
            current, info = self.selected
            state = current.state()
            with current.lock:
                state["canSend"] = state["canSend"] and not current.child_start_pending
                allowed = (state["canSend"] and state["version"] == current.version
                           and not current.requests and not current.switch_uncertain and
                           current.children.issubset(current.roles))
            return dict(state, project=dict(info), catalog=self.catalog, canSwitch=allowed)
        finally:
            self.gate.release()

    def action(self, body):
        with self.gate:
            if body.get("runId") != self.current.run_id:
                raise RuntimeError
            payload = {k: v for k, v in body.items() if k != "runId"}
            if payload.get("action") == "send" and not self.current.root:
                # Keep lazy startup for the original checkout, with the same checks as a switch.
                if self.current.version != payload.get("version"):
                    raise RuntimeError
                initial = Controller(REPO)
                try:
                    initial._connect()
                    params, models = session_options(initial.client, REPO)
                    verify_session(initial.start(params), REPO, models)
                except Exception as error:
                    initial.close()
                    current, info = self.selected
                    pending = str(error) if isinstance(error, Pending) else (
                        "Verifique a configuração do Codex e abra o projeto novamente.")
                    self.selected = (current, dict(info, pending=pending))
                    raise RuntimeError from None
                initial.run_id = self.current.run_id
                self.current.close()
                _, info = self.selected
                self.selected = (initial, dict(root=info["root"], name=info["name"], models=models))
            self.current.action(payload)

    def project(self, body):
        with self.gate:
            active = self.current
            if body.get("runId") != active.run_id:
                raise RuntimeError
            active.state()
            with active.lock:
                ready(active, body.get("version"))
            if set(body) == {"runId", "version", "path"}:
                return self._inspect(body["path"])
            if set(body) != {"runId", "version", "ticket"}:
                raise ValueError
            if not self.preview or self.preview[0] != body["ticket"]:
                raise RuntimeError
            _, path, before, models = self.preview
            self.preview = None
            try:
                if inspect_project(path) != before:
                    raise RuntimeError
            except ValueError:
                raise RuntimeError from None
            candidate = Controller(Path(before["root"]))
            try:
                candidate._connect()
                params, effective = session_options(candidate.client, candidate.repo)
                if effective != models:
                    raise Pending("Os modelos mudaram. Verifique a pasta novamente.")
                result = candidate.start(params)
                verify_session(result, candidate.repo, models)
                active.state()
                with active.lock:
                    ready(active, body["version"])
                    self.selected = (candidate, dict(root=before["root"], name=candidate.repo.name,
                                                    branch=before["branch"], models=models))
            except Pending as error:
                return {"pending": str(error)}
            except Exception:
                return {"pending": "O Codex não confirmou a sessão. Confira a versão, os modelos e as permissões."}
            finally:
                if self.current is not candidate:
                    candidate.close()
            active.close()
            return {"runId": candidate.run_id}

    def _inspect(self, path):
        self.preview = None
        try:
            info = inspect_project(path)
        except ValueError as error:
            return {"error": str(error)}
        temp = Controller(Path(info["root"]))
        try:
            temp._connect()
            _, models = session_options(temp.client, temp.repo)
        except Pending as error:
            return dict(info, pending=str(error))
        except Exception:
            return dict(info, pending="Confira a conexão, o CLI e a configuração do Codex.")
        finally:
            temp.close()
        ticket = secrets.token_urlsafe()
        self.preview = (ticket, path, info, models)
        return dict(info, ticket=ticket, models=models)

    def close(self):
        with self.gate:
            self.current.close()
