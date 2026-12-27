"""Offline project selection tests. No repositories or subprocesses required."""

import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

if __package__:
    from . import projects
else:
    import projects


ROOT = Path(Path.cwd().anchor) / "Projetos & testes!" / "ação [1]"
HEAD = "0123456789abcdef" * 2 + "01234567"


def reply(text):
    return subprocess.CompletedProcess(["git"], 0, stdout=text.encode("utf-8"))


def discovery(root=ROOT):
    return reply(f"true\nfalse\nfalse\n{root.as_posix()}\n")


def status(changes="", branch="tarefa/seleção", head=HEAD):
    return reply(f"# branch.oid {head}\0# branch.head {branch}\0{changes}")


class ProjectsTest(unittest.TestCase):
    def setUp(self):
        self.run = self.enterContext(patch.object(subprocess, "run"))
        self.resolve = self.enterContext(patch.object(Path, "resolve", autospec=True))
        self.resolve.side_effect = lambda path, *, strict: path
        self.is_dir = self.enterContext(patch.object(Path, "is_dir", return_value=True))

    def test_checkout_from_subdirectory_preserves_names_and_index_columns(self):
        selected = ROOT / "sub pasta"
        self.run.side_effect = [discovery(), reply(""), status(
            "# branch.upstream origin/main\0"
            "1 .M N... 100644 100644 100644 a b  relatório final.md\0"
            "1 A. N... 000000 100644 100644 a b criado.txt\0"
            "2 R. N... 100644 100644 100644 a b R100 novo ç.txt\0antigo ç.txt\0"
            "u UU N... 100644 100644 100644 100644 a b c conflito.txt\0"
            "? pasta/café & pão.txt\0"
        )]
        self.assertEqual(projects.inspect_project(str(selected)), {
            "root": str(ROOT), "branch": "tarefa/seleção", "head": HEAD,
            "changes": [" M  relatório final.md", "A  criado.txt",
                        "R  antigo ç.txt -> novo ç.txt", "UU conflito.txt",
                        "?? pasta/café & pão.txt"],
        })
        for call, folder in zip(self.run.call_args_list, [selected, ROOT, ROOT], strict=True):
            argv = call.args[0]
            self.assertEqual(argv[argv.index("-C") + 1], str(folder))

    def test_junction_into_linked_worktree_uses_its_own_detached_head(self):
        alias = ROOT.parent / "atalho"
        worktree = ROOT.parent / "segunda árvore"
        self.resolve.side_effect = [worktree / "src", worktree]
        self.run.side_effect = [discovery(worktree), reply(""), status(branch="(detached)")]
        self.assertEqual(projects.inspect_project(str(alias)), {
            "root": str(worktree), "branch": f"detached {HEAD[:12]}",
            "head": HEAD, "changes": [],
        })
        self.assertIn(str(worktree / "src"), self.run.call_args_list[0].args[0])
        self.assertIn(str(worktree), self.run.call_args.args[0])
        self.assertTrue(all(call.kwargs["strict"] for call in self.resolve.call_args_list))

    def test_unborn_branch(self):
        self.run.side_effect = [discovery(), reply(""), status("? início\0", "main", "(initial)")]
        self.assertEqual(projects.inspect_project(str(ROOT)), {
            "root": str(ROOT), "branch": "main", "head": "", "changes": ["?? início"],
        })

    def test_read_only_commands_and_filter_overrides(self):
        self.run.side_effect = [discovery(), reply(
            "filter.lfs.clean\0filter.lfs.required\0filter.A=B.test.process\0"
            "alias.untrusted\0core.fsmonitor\0"
        ), status()]
        with patch.dict(os.environ, {
            "GIT_DIR": "other", "GIT_WORK_TREE": "other", "GIT_INDEX_FILE": "other",
            "GIT_TRACE": "trace", "GIT_CONFIG_PARAMETERS": "injected",
        }):
            projects.inspect_project(str(ROOT))
        for call, command in zip(self.run.call_args_list, ["rev-parse", "config", "status"], strict=True):
            args, opts = call.args[0], call.kwargs
            self.assertEqual(args[0], "git")
            for arg in (command, "--no-optional-locks", "--no-pager", "core.fsmonitor=false",
                        f"core.hooksPath={os.devnull}", "status.submoduleSummary=false"):
                self.assertIn(arg, args)
            self.assertFalse(opts.get("shell"))
            self.assertTrue(opts["check"])
            self.assertGreater(opts["timeout"], 0)
            self.assertEqual(opts["stdin"], subprocess.DEVNULL)
            env = opts["env"]
            self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "")
            self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
            for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_TRACE", "GIT_CONFIG_PARAMETERS"):
                self.assertNotIn(key, env)
        config = self.run.call_args_list[1].args[0]
        for arg in ("--name-only", "--includes", "--null"):
            self.assertIn(arg, config)
        for arg in ("--porcelain=v2", "-z", "--untracked-files=all", "--ignore-submodules=dirty"):
            self.assertIn(arg, args)
        settings = {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"]
                    for i in range(int(env["GIT_CONFIG_COUNT"]))}
        for driver in ("lfs", "A=B.test"):
            for action in ("process", "clean", "smudge"):
                self.assertEqual(settings[f"filter.{driver}.{action}"], "")
            self.assertEqual(settings[f"filter.{driver}.required"], "false")

    def test_invalid_path_file_and_missing_directory_never_run_git(self):
        for path in (None, "", "  ", "relative", str(ROOT) + "\0", str(ROOT / ".Git" / "objects")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                projects.inspect_project(path)
        self.is_dir.return_value = False
        with self.assertRaisesRegex(ValueError, "Pasta"):
            projects.inspect_project(str(ROOT / "arquivo"))
        self.resolve.side_effect = FileNotFoundError("privado")
        with self.assertRaisesRegex(ValueError, "inexistente"):
            projects.inspect_project(str(ROOT))
        self.run.assert_not_called()

    def test_alias_into_git_metadata(self):
        self.resolve.side_effect = [ROOT / ".git" / "worktrees" / "outro"]
        with self.assertRaisesRegex(ValueError, r"\.git"):
            projects.inspect_project(str(ROOT))
        self.run.assert_not_called()

    def test_bare_git_directory_and_unrelated_root_stop_before_status(self):
        for result in (reply(f"false\ntrue\ntrue\n{ROOT}\n"), reply(f"false\ntrue\nfalse\n{ROOT}\n"),
                       discovery(ROOT.parent / "outro")):
            with self.subTest(result=result), self.assertRaises(ValueError):
                self.run.reset_mock()
                self.run.return_value = result
                projects.inspect_project(str(ROOT))
            self.run.assert_called_once()

    def test_incomplete_config_or_status_cannot_produce_a_clean_preview(self):
        for responses in (
            [discovery(), reply("filter.truncated")],
            [discovery(), reply(""), status("? nome incompleto")],
            [discovery(), reply(""), status("2 R. N... 100644 100644 100644 a b R100 novo\0")],
            [discovery(), reply(""), status(branch="(detached)", head="(initial)")],
            [discovery(), reply(""), status(head="")],
        ):
            with self.subTest(responses=responses), self.assertRaises(ValueError):
                self.run.side_effect = responses
                projects.inspect_project(str(ROOT))

    def test_non_git_missing_git_timeout_and_failed_config_do_not_leak_details(self):
        error = subprocess.CalledProcessError(128, ["git", "privado"], stderr=b"segredo")
        for responses, reason in (
            ([error], "checkout Git"),
            ([FileNotFoundError("privado")], "Git não encontrado"),
            ([discovery(), error], "segurança"),
            ([discovery(), reply(""), subprocess.TimeoutExpired("privado", 15)], "Tempo esgotado"),
            ([discovery(), reply(""), reply("segredo")], "inválido"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason) as raised:
                self.run.side_effect = responses
                projects.inspect_project(str(ROOT))
            self.assertNotRegex(str(raised.exception), "privado|segredo|Projetos")
