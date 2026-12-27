"""Read-only preview of a single local Git checkout selected in Studio."""

import os
from pathlib import Path
import re
import subprocess


def _directory(value):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError("Informe o caminho absoluto de uma pasta local.")
    path = Path(value)
    if not path.is_absolute() or path.drive.startswith("\\\\"):
        raise ValueError("Informe o caminho absoluto de uma pasta local.")
    try:
        resolved = path.resolve(strict=True)
        if resolved.drive.startswith("\\\\") or not resolved.is_dir():
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise ValueError("Pasta local inexistente ou inacessível.") from None
    if any(part.casefold() == ".git" for part in path.parts + resolved.parts):
        raise ValueError("Selecione uma pasta de trabalho fora de .git.")
    return resolved


def _git(directory, *args, overrides=None):
    # Never inherit a different checkout, index, injected config or trace files.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    if overrides:
        # Separate keys and values also handle driver names containing '='.
        env["GIT_CONFIG_COUNT"] = str(len(overrides))
        for i, (key, value) in enumerate(overrides.items()):
            env[f"GIT_CONFIG_KEY_{i}"] = key
            env[f"GIT_CONFIG_VALUE_{i}"] = value
    command = [
        "git", "--no-pager", "--no-optional-locks", "-C", str(directory),
        "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}",
        "-c", "core.untrackedCache=false", "-c", "status.submoduleSummary=false",
        *args,
    ]
    try:
        return subprocess.run(
            command, env=env, check=True, timeout=15, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ).stdout.decode("utf-8")
    except FileNotFoundError:
        raise ValueError("Git não encontrado. Verifique a instalação.") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Tempo esgotado ao consultar o Git.") from None
    except (OSError, ValueError, subprocess.CalledProcessError):
        if args[0] == "rev-parse":
            raise ValueError("Selecione um checkout Git acessível, fora de .git e não bare.") from None
        raise ValueError("Não foi possível consultar as alterações locais com segurança.") from None


def _disable_filters(root):
    # Even status can invoke clean/process. Include worktree and conditional
    # configuration, and read only names, never the configured commands.
    names = _git(root, "config", "--includes", "--null", "--name-only", "--list")
    if names and not names.endswith("\0"):
        raise ValueError("Não foi possível verificar os filtros Git.")
    overrides = {}
    for key in names.split("\0"):
        driver = key.rpartition(".")[0]
        if driver.startswith("filter."):
            overrides[f"{driver}.process"] = ""
            overrides[f"{driver}.clean"] = ""
            overrides[f"{driver}.smudge"] = ""
            overrides[f"{driver}.required"] = "false"
    return overrides


def _status(output):
    # Porcelain v2 uses NUL separators, including between both rename paths.
    if not output.endswith("\0"):
        raise ValueError("Formato de alterações Git inválido.")
    records = iter(output.removesuffix("\0").split("\0"))
    head = branch = ""
    changes = []
    for record in records:
        if record.startswith("# branch.oid "):
            head = record.removeprefix("# branch.oid ")
        elif record.startswith("# branch.head "):
            branch = record.removeprefix("# branch.head ")
        elif record.startswith("# "):
            continue
        elif record.startswith("? ") and record[2:]:
            changes.append("?? " + record[2:])
        else:
            fields = {"1 ": 8, "2 ": 9, "u ": 10}.get(record[:2], 0)
            parts = record.split(" ", fields)
            if not fields or len(parts) != fields + 1 or not parts[-1]:
                raise ValueError("Formato de alterações Git inválido.")
            name = parts[-1]
            if parts[0] == "2":
                old = next(records, None)
                if not old:
                    raise ValueError("Renomeação Git incompleta.")
                name = f"{old} -> {name}"
            changes.append(f"{parts[1].replace('.', ' ')} {name}")
    unborn = head == "(initial)" and branch != "(detached)"
    valid_oid = re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", head)
    if not branch or branch == "(unknown)" or not (unborn or valid_oid):
        raise ValueError("Não foi possível identificar o HEAD do checkout Git.")
    if branch == "(detached)":
        branch = f"detached {head[:12]}"
    return {"branch": branch, "head": "" if unborn else head, "changes": changes}


def inspect_project(path: str) -> dict:
    """Resolve a checkout or linked worktree without switching or updating it."""
    selected = _directory(path)
    info = _git(selected, "rev-parse", "--is-inside-work-tree", "--is-inside-git-dir",
                "--is-bare-repository", "--show-toplevel")
    flags = info.split("\n", 3)
    if len(flags) != 4 or flags[:3] != ["true", "false", "false"]:
        raise ValueError("Selecione uma pasta de trabalho Git, fora de .git e não bare.")
    root = _directory(flags[3].removesuffix("\n"))
    if not selected.is_relative_to(root):
        raise ValueError("A raiz Git não contém a pasta selecionada.")
    output = _git(
        root, "status", "--porcelain=v2", "-z", "--branch", "--no-ahead-behind",
        "--no-show-stash", "--ignore-submodules=dirty", "--untracked-files=all",
        overrides=_disable_filters(root),
    )
    return {"root": str(root), **_status(output)}
