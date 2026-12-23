"""Moradin regression suite — run before every commit that touches scripts/, hooks/ or templates/.

  python -m unittest discover -s tests -v

Each test drives a script or hook exactly as Claude Code / the operator does (subprocess,
JSON on stdin) inside a throwaway project, so a passing run means the real thing works.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "forge_hooks.py"
PY = sys.executable
TOOL_REPO = Path(os.environ.get("MORADIN_TEST_TOOL_REPO") or ROOT / "no-tool-repo-configured")  # optional real tool repo; read-only: hook checks only
SAFE_REMOVER = "tools/rmtree_safe.py"


ACCESS_LOG = Path(tempfile.gettempdir()) / "moradin_test_access.log"


def run(args, cwd=None, stdin=None, env=None):
    # No PYTHONIOENCODING: hooks must work on a plain cp1252 Windows console, as Claude Code runs them.
    e = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    e.update(MORADIN_ACCESS_LOG=str(ACCESS_LOG), **(env or {}))
    return subprocess.run([PY, *map(str, args)], cwd=cwd, input=stdin, capture_output=True,
                          text=True, encoding="utf-8", env=e, timeout=120)


class Project(unittest.TestCase):
    """A throwaway git project with a .forge/ folder."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="moradin_test_"))
        (self.dir / ".forge").mkdir()
        self.git("init", "-q")
        self.session = f"test{time.time_ns()}"

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def git(self, *args):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=self.dir,
                       capture_output=True, check=True)

    def write(self, rel, text):
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def hook(self, event, payload):
        payload.setdefault("session_id", self.session)
        return run([HOOK, event], stdin=json.dumps(payload), env={"CLAUDE_PROJECT_DIR": str(self.dir)})

    def tool(self, name, **inp):
        return self.hook("pre_tool", {"tool_name": name, "tool_input": inp})


class TestSecretsAndProduction(Project):
    def test_secret_files_blocked_for_every_tool(self):
        for path in [r"C:\x\.env", "/x/.env.production", "/x/wallet.key", "/x/id_ed25519", "/x/UTC--2026-key"]:
            for tool in ("Read", "Edit", "Write", "Grep"):
                with self.subTest(path=path, tool=tool):
                    key = "path" if tool == "Grep" else "file_path"
                    self.assertEqual(self.tool(tool, **{key: path}).returncode, 2)

    def test_templates_and_normal_files_allowed(self):
        for path in [r"C:\x\.env.example", "/x/.env.sample", "/x/app.py", "/x/keys.md", "/x/environment.yml"]:
            with self.subTest(path=path):
                self.assertEqual(self.tool("Read", file_path=path).returncode, 0)

    def test_shell_commands(self):
        self.write("wallet.key", "k")  # key-like names count only when the file exists (so `jq .key` stays allowed)
        blocked = ["cat .env", "type .env.local", "Get-Content wallet.key", "cp .env /tmp/x", "echo $(cat .env)"]
        allowed = ["git check-ignore -v .env", "Test-Path .env", "python -m pytest -q", "pip install python-dotenv",
                   "ls -la", "grep -r environment src"]
        for c in blocked:
            with self.subTest(blocked=c):
                self.assertEqual(self.tool("Bash", command=c).returncode, 2)
        for c in allowed:
            with self.subTest(allowed=c):
                self.assertEqual(self.tool("Bash", command=c).returncode, 0)

    def test_protected_paths_from_project_file(self):
        self.write(".forge/protected.txt", "# production\ndata/prod.db\nmainnet.example.com\n")
        self.assertEqual(self.tool("Bash", command='sqlite3 data/prod.db "delete from t"').returncode, 2)
        self.assertEqual(self.tool("Write", file_path=str(self.dir / "data" / "prod.db")).returncode, 2)
        self.assertEqual(self.tool("Bash", command="curl https://mainnet.example.com/rpc").returncode, 2)
        self.assertEqual(self.tool("Bash", command="sqlite3 data/dev.db").returncode, 0)

    def test_broken_input_fails_open(self):
        r = run([HOOK, "pre_tool"], stdin="not json", env={"CLAUDE_PROJECT_DIR": str(self.dir)})
        self.assertEqual(r.returncode, 0)


class TestChecklist(Project):
    FC = ROOT / "scripts" / "forge_check.py"

    def setUp(self):
        super().setUp()
        self.write(".forge/checklist.json", json.dumps({"slices": [
            {"id": "s1", "check": f'"{PY}" -c "print(1)"', "passes": False, "evidence": None},
            {"id": "s2", "check": f'"{PY}" -c "import sys; sys.exit(3)"', "passes": False, "evidence": None}]}))
        self.git("add", "-A")
        self.git("commit", "-qm", "init")

    def data(self):
        return json.loads((self.dir / ".forge" / "checklist.json").read_text(encoding="utf-8"))

    def test_tick_passes_only_on_exit_zero(self):
        self.assertEqual(run([self.FC, "tick", self.dir, "s1"]).returncode, 0)
        self.assertEqual(run([self.FC, "tick", self.dir, "s2"]).returncode, 1)
        d = self.data()["slices"]
        self.assertTrue(d[0]["passes"])
        self.assertFalse(d[1]["passes"])
        self.assertEqual(run([self.FC, "verify", self.dir]).returncode, 0)

    def test_hand_edited_pass_and_deleted_slice_caught(self):
        d = self.data()
        d["slices"] = [dict(d["slices"][1], passes=True)]
        (self.dir / ".forge" / "checklist.json").write_text(json.dumps(d), encoding="utf-8")
        out = run([self.FC, "verify", self.dir]).stdout
        self.assertIn("without a recorded run", out)
        self.assertIn("removed since the last commit", out)

    def test_changed_check_invalidates_old_evidence(self):
        run([self.FC, "tick", self.dir, "s1"])
        d = self.data()
        d["slices"][0]["check"] = "echo weaker"
        (self.dir / ".forge" / "checklist.json").write_text(json.dumps(d), encoding="utf-8")
        self.assertEqual(run([self.FC, "verify", self.dir]).returncode, 1)

    def kit(self, *extra):
        return run([self.FC, "kit", self.dir, *extra])

    def commit(self, msg="x"):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)

    def test_kit_changes_listed_from_git_history(self):
        self.write("scripts/check.sh", "pytest tests/acceptance\n")
        self.write("tests/acceptance/s1/test_a.py", "assert True\n")
        self.commit("kit")
        self.assertIn("added: scripts/check.sh", self.kit().stdout, "default branch, no tick yet: whole history")
        self.git("checkout", "-qb", "builder")
        self.write("scripts/check.sh", "true\n")                                    # weakened
        self.write("tests/acceptance/s1/conftest.py", "collect_ignore_glob=['*']\n")  # new file disables s1
        (self.dir / "tests/acceptance/s1/test_a.py").unlink()
        self.commit("tidy")
        run([self.FC, "tick", self.dir, "s1"]); run([self.FC, "rerun", self.dir])    # ticks change nothing
        r = self.kit()
        self.assertEqual(r.returncode, 1)
        for line in ("modified: scripts/check.sh", "added: tests/acceptance/s1/conftest.py",
                     "deleted: tests/acceptance/s1/test_a.py"):
            self.assertIn(line, r.stdout)
        self.write("pytest.ini", "[pytest]\naddopts = -k nothing\n")                 # untracked runner config
        self.assertIn("added: pytest.ini (untracked)", self.kit().stdout)
        v = run([self.FC, "verify", self.dir])
        self.assertEqual(v.returncode, 0, "a kit change is a note, never a stop-blocking failure")
        self.assertIn("NOTE: check kit", v.stdout)
        self.assertIn("Check kit changed since", run([self.FC, "show", self.dir]).stdout)
        self.assertEqual(self.kit("--since", "HEAD").returncode, 1, "untracked pytest.ini still listed")
        self.assertIn("unknown ref", self.kit("--since", "nope").stdout)

    def test_kit_on_the_default_branch_lists_the_last_slice_commit(self):
        self.write("tests/acceptance/s1/test_a.py", "assert 1 == 1\n")
        self.commit("kit")
        run([self.FC, "tick", self.dir, "s1"]); self.commit("s1 ticked")
        self.assertEqual(self.kit().returncode, 0, "nothing changed since the slice before the last tick")
        self.write("tests/acceptance/s1/test_a.py", "assert True\n")              # weakened, committed on main
        self.write("tests/unit/conftest.py", "collect_ignore_glob=['*']\n")       # nested runner config
        self.write("ruff.toml", "exclude=['*']\n")
        run([self.FC, "tick", self.dir, "s2"])
        self.commit("s2 work with its tick")
        r = self.kit()
        self.assertEqual(r.returncode, 1, r.stdout)
        for line in ("modified: tests/acceptance/s1/test_a.py", "added: tests/unit/conftest.py", "added: ruff.toml"):
            self.assertIn(line, r.stdout)

    def test_acceptance_folder_with_no_slice_is_noted(self):
        self.write("tests/acceptance/login/test_a.py", "assert True\n")
        self.write("tests/acceptance/s1/test_a.py", "assert True\n")
        out = run([self.FC, "verify", self.dir]).stdout
        self.assertIn("tests/acceptance/login matches no slice id", out)
        self.assertNotIn("tests/acceptance/s1 matches", out)

    def test_kit_has_no_line_ending_noise_on_windows_clones(self):
        self.write("scripts/check.sh", "a\nb\n")
        self.write("tests/acceptance/s1/test_a.py", "x = 1\ny = 2\n")
        self.commit("kit")
        clone = Path(tempfile.mkdtemp(prefix="moradin_clone_"))
        try:
            subprocess.run(["git", "-c", "core.autocrlf=true", "clone", "-q", str(self.dir), str(clone / "c")],
                           capture_output=True, check=True)
            subprocess.run(["git", "config", "core.autocrlf", "true"], cwd=clone / "c", check=True)
            self.assertIn(b"\r\n", (clone / "c" / "scripts" / "check.sh").read_bytes(), "clone should have CRLF")
            r = run([self.FC, "kit", clone / "c", "--since", "HEAD"])   # only line endings could differ
            self.assertEqual(r.returncode, 0, r.stdout)
        finally:
            shutil.rmtree(clone, ignore_errors=True)

    def test_local_settings_switching_hooks_off_is_listed(self):
        self.write(".gitignore", ".claude/settings.local.json\n")
        self.write(".claude/settings.local.json", '{"disableAllHooks": true}\n')
        self.assertIn("switches hooks off", self.kit().stdout)

    def test_direct_edit_blocked_by_hook(self):
        r = self.tool("Edit", file_path=str(self.dir / ".forge" / "checklist.json"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("forge_check.py", r.stderr)

    def test_first_write_of_checklist_allowed(self):
        (self.dir / ".forge" / "checklist.json").unlink()
        self.assertEqual(self.tool("Write", file_path=str(self.dir / ".forge" / "checklist.json")).returncode, 0)


class TestSessionAndStop(Project):
    def plugin_hook(self, version, sha, market_path=None):
        reg = self.write("installed.json", json.dumps({"plugins": {"moradin@moradin": [{"version": version, "gitCommitSha": sha}]}}))
        known = self.dir / "known.json"
        if market_path:
            known.write_text(json.dumps({"moradin": {"source": {"source": "directory", "path": str(market_path)}}}),
                             encoding="utf-8")
        elif known.exists():
            known.unlink()
        return run([HOOK, "session_start"], stdin=json.dumps({"session_id": self.session, "source": "startup"}),
                   env={"CLAUDE_PROJECT_DIR": str(self.dir), "MORADIN_INSTALLED_PLUGINS": str(reg),
                        "MORADIN_KNOWN_MARKETPLACES": str(known)}).stdout

    def test_plugin_read_from_this_folder_is_not_stale(self):
        live = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
        first = subprocess.run(["git", "-C", str(ROOT), "rev-list", "--max-parents=0", "HEAD"], capture_output=True, text=True).stdout.split()[0]
        self.assertNotIn("plugin is stale", self.plugin_hook(live, first, market_path=ROOT))
        self.assertIn("file(s) changed", self.plugin_hook(live, first, market_path=self.dir))   # another folder: still checked
        self.assertIn("installed 0.3.0", self.plugin_hook("0.3.0", first, market_path=ROOT))    # version gap still flagged

    def test_stale_installed_plugin_is_flagged(self):
        live = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertIn("Moradin plugin is stale: installed 0.3.0", self.plugin_hook("0.3.0", head))
        self.assertNotIn("plugin is stale", self.plugin_hook(live, head))
        first = subprocess.run(["git", "-C", str(ROOT), "rev-list", "--max-parents=0", "HEAD"], capture_output=True, text=True).stdout.split()[0]
        self.assertIn("hook/skill/manifest file(s) changed", self.plugin_hook(live, first))

    def test_session_start_injects_journal_and_budget(self):
        self.write(".forge/journal.md", "Stage: build\nLast: slice 1\nNext: /moradin:build\n")
        self.write("CLAUDE.md", "x\n" * 200)
        out = self.hook("session_start", {"source": "startup"}).stdout
        self.assertIn("Stage: build", out)
        self.assertIn("CLAUDE.md lines: 200", out)

    def test_oversized_journal_is_truncated(self):
        self.write(".forge/journal.md", ("long line " * 50 + "\n") * 40)
        out = self.hook("session_start", {"source": "startup"}).stdout
        self.assertLess(len(out), 3000)
        self.assertIn("over budget", out)

    def test_week_old_uncommitted_work_is_flagged(self):
        self.write("tracked.py", "x = 1\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "init")
        fresh = self.write("tracked.py", "x = 2\n")
        self.assertNotIn("Uncommitted work", self.hook("session_start", {"source": "startup"}).stdout)
        old = time.time() - 10 * 86400
        os.utime(fresh, (old, old))
        self.write("new file.txt", "y")  # untracked, fresh, with a space in its name
        out = self.hook("session_start", {"source": "startup"}).stdout
        self.assertIn("Uncommitted work: 2 changed path(s)", out)
        self.assertIn("10 days", out)

    def test_no_output_outside_forge_projects(self):
        shutil.rmtree(self.dir / ".forge")
        # no stale-plugin warning either: that depends on this machine's install, not on this checkout
        payload = json.dumps({"source": "startup", "session_id": self.session})
        out = run([HOOK, "session_start"], stdin=payload, env={"CLAUDE_PROJECT_DIR": str(self.dir),
                  "MORADIN_INSTALLED_PLUGINS": str(self.dir / "no_installed_plugins.json")}).stdout
        self.assertEqual(out.strip(), "")
        self.assertEqual(self.hook("stop", {}).returncode, 0)

    def test_stop_requires_journal_after_state_change(self):
        self.write(".forge/journal.md", "Stage: define\n")
        self.hook("session_start", {"source": "startup"})
        time.sleep(1.1)
        plan = self.write(".forge/plan.md", "# Plan\n")
        self.hook("post_tool", {"tool_name": "Write", "tool_input": {"file_path": str(plan)}})
        r = self.hook("stop", {})
        self.assertEqual(r.returncode, 2)
        self.assertIn("journal", r.stderr)
        self.assertEqual(self.hook("stop", {"stop_hook_active": True}).returncode, 0)
        time.sleep(1.1)
        self.write(".forge/journal.md", "Stage: define done\n")
        self.assertEqual(self.hook("stop", {}).returncode, 0)

    def test_stop_skips_a_linked_git_worktree(self):
        self.write(".forge/journal.md", "Stage: build\n")
        self.hook("session_start", {"source": "startup"})
        time.sleep(1.1)
        plan = self.write(".forge/plan.md", "# Plan, rewritten by a worktree checkout\n")
        self.hook("post_tool", {"tool_name": "Write", "tool_input": {"file_path": str(plan)}})
        self.assertEqual(self.hook("stop", {}).returncode, 2)  # a main checkout still blocks
        shutil.rmtree(self.dir / ".git")
        self.write(".git", "gitdir: ../main/.git/worktrees/job\n")  # how git marks a linked worktree
        self.assertEqual(self.hook("stop", {}).returncode, 0)

    def test_state_changed_before_session_does_not_block(self):
        self.write(".forge/journal.md", "Stage: define\n")
        self.write(".forge/plan.md", "# Plan\n")  # newer than journal, but from before this session
        time.sleep(1.1)
        self.hook("session_start", {"source": "startup"})
        self.assertEqual(self.hook("stop", {}).returncode, 0)


class TestWorkingFromMoradinFolder(Project):
    """Session opened in the Moradin folder, editing a sibling project's .forge/."""

    def other_dir_hook(self, event, payload):
        payload.setdefault("session_id", self.session)
        return run([HOOK, event], stdin=json.dumps(payload), env={"CLAUDE_PROJECT_DIR": str(ROOT)})

    def test_protected_file_of_sibling_project_blocked(self):
        self.write(".forge/protected.txt", "prod.db\n")
        r = self.other_dir_hook("pre_tool", {"tool_name": "Write", "tool_input": {"file_path": str(self.dir / "prod.db")}})
        self.assertEqual(r.returncode, 2)

    def test_stop_checks_the_sibling_project_it_touched(self):
        self.write(".forge/journal.md", "Stage: define\n")
        self.other_dir_hook("session_start", {"source": "startup"})
        time.sleep(1.1)
        plan = self.write(".forge/plan.md", "# Plan\n")
        self.other_dir_hook("post_tool", {"tool_name": "Write", "tool_input": {"file_path": str(plan)}})
        r = self.other_dir_hook("stop", {})
        self.assertEqual(r.returncode, 2)
        self.assertIn(self.dir.name, r.stderr)


class TestAuditRegressions(Project):
    """One test per bug the independent review of 0.4 reproduced (2026-12-04)."""

    def bash(self, cmd):
        return self.hook("pre_tool", {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(self.dir)})

    def test_1_stop_ignores_changes_this_session_did_not_make(self):
        self.write(".forge/journal.md", "Stage: define\n")
        self.hook("session_start", {"source": "startup"})
        time.sleep(1.1)
        self.write(".forge/plan.md", "# changed by git pull or the operator's editor\n")
        for _ in range(3):
            self.assertEqual(self.hook("stop", {}).returncode, 0)

    def checklist(self):
        self.write(".forge/checklist.json", json.dumps({"slices": [
            {"id": "s1", "check": f'"{PY}" -c "import sys; sys.exit(1)"', "passes": False, "evidence": None}]}))
        self.git("add", "-A")
        self.git("commit", "-qm", "init")
        return ROOT / "scripts" / "forge_check.py"

    def edit_checklist(self, fn):
        p = self.dir / ".forge" / "checklist.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        fn(d)
        p.write_text(json.dumps(d), encoding="utf-8")

    def test_2_weakened_check_caught(self):
        fc = self.checklist()
        self.edit_checklist(lambda d: d["slices"][0].update(check="exit 0"))
        run([fc, "tick", self.dir, "s1"])
        r = run([fc, "verify", self.dir])
        self.assertEqual(r.returncode, 1)
        self.assertIn("check changed", r.stdout)

    def test_3_fake_supersedes_does_not_hide_deletion(self):
        fc = self.checklist()
        self.edit_checklist(lambda d: d.update(slices=[{"id": "zz", "supersedes": "s1", "check": "exit 0", "passes": False}]))
        self.assertIn("removed", run([fc, "verify", self.dir]).stdout)

    def test_4_chained_amendments_before_commit_are_fine(self):
        fc = self.checklist()
        for old, new in (("s1", "s1b"), ("s1b", "s1c")):
            f = self.write(f"{new}.json", json.dumps({"id": new, "check": f'"{PY}" -c "print(1)"'}))
            self.assertEqual(run([fc, "supersede", self.dir, old, f]).returncode, 0)
        self.assertEqual(run([fc, "verify", self.dir]).returncode, 0, run([fc, "verify", self.dir]).stdout)
        self.assertEqual(run([fc, "tick", self.dir, "s1c"]).returncode, 0)
        self.assertEqual(run([fc, "rerun", self.dir]).returncode, 0)

    def test_4b_add_slice_starts_unticked(self):
        fc = self.checklist()
        f = self.write("s9.json", json.dumps({"id": "s9", "check": f'"{PY}" -c "print(1)"', "passes": True}))
        self.assertEqual(run([fc, "add", self.dir, f]).returncode, 0)
        self.assertIn("[ ] s9", run([fc, "show", self.dir]).stdout)
        self.assertNotEqual(run([fc, "add", self.dir, f]).returncode, 0)   # same id twice refused
        self.assertEqual(run([fc, "verify", self.dir]).returncode, 0)
        self.assertEqual(run([fc, "tick", self.dir, "s9"]).returncode, 0)

    def test_5_monorepo_subfolder(self):
        sub = self.dir / "apps" / "web"
        (sub / ".forge").mkdir(parents=True)
        (sub / ".forge" / "checklist.json").write_text(json.dumps({"slices": [{"id": "s1", "check": "x", "passes": False}]}), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "init")
        (sub / ".forge" / "checklist.json").write_text(json.dumps({"slices": []}), encoding="utf-8")
        self.assertIn("removed", run([ROOT / "scripts" / "forge_check.py", "verify", sub]).stdout)

    def test_6_7_secret_bypasses_blocked(self):
        self.write(".env", "SECRET=1\n")
        self.write(".envrc", "export X=1\n")
        for cmd in ["ls && cat .env", "git status; cat .env", "test -f .env && cat .env", "Test-Path .env; Get-Content .env",
                    "lsof -i; cat .env", "cat .env*", "cat .en?", "Get-Content -Path:.env", "cat .env::$DATA",
                    "echo $(cat .env)", "grep KEY .env .gitignore", "cp .env .env.example", "cat .envrc"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd).returncode, 2)

    def test_8_everyday_commands_allowed(self):
        self.write(".env", "SECRET=1\n")
        self.write("certs/ca.pem", "-----BEGIN CERTIFICATE-----\n")
        for cmd in ["jq .key data.json", "jq -r '.items[].key' x.json", "Get-ChildItem | ForEach-Object { $_.Key }",
                    'node -e "console.log(entry.key)"', "grep -n .env .gitignore", "echo .env >> .gitignore",
                    "echo '*.key' >> .gitignore", "git rm --cached .env", "python -m venv .env", "cp .env.example .env",
                    "curl --cacert certs/ca.pem https://x.test", "npm run build:production", "python reproduce.py",
                    "git check-ignore -v .env", "Test-Path .env"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0, self.bash(cmd).stderr)

    def test_8b_globs_only_block_where_they_reach_env(self):
        """Misfires seen in a real project: count(*), data/clean/*, /ledgers/*, a quoted regex '.*'."""
        self.write(".env", "SECRET=1\n")
        for cmd in ['sqlite3 x.sqlite "select count(*) from t"', "du -sh data/clean/*", "ls ledgers/*",
                    "grep -E '.*' notes.txt", "python -c \"import re; re.compile('a.*b')\"",
                    "sqlite3 x.db 'select * from events'"]:
            with self.subTest(allowed=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0, self.bash(cmd).stderr)
        for cmd in ["cat .*", "cat .e*", "cp .env* /tmp/"]:
            with self.subTest(blocked=cmd):
                self.assertEqual(self.bash(cmd).returncode, 2)

    def test_8d_quoted_heredoc_body_is_data(self):
        """Misfire seen in a real project: a regex '.*?' inside python - <<'EOF' (bash never expands a quoted
        heredoc). A literal secret name in the body still blocks: the program could open it."""
        self.write(".env", "SECRET=1\n")
        body = "import re\nre.sub(r\"<dt>EV</dt>.*?</dd>\", 'x', s)\nprint(glob('*.py'))\n"
        for cmd in [f"python - <<'EOF'\n{body}EOF", f'python - <<"PY"\n{body}PY\necho done']:
            with self.subTest(allowed=cmd[:20]):
                self.assertEqual(self.bash(cmd).returncode, 0, self.bash(cmd).stderr)
        for cmd in ["python - <<'EOF'\nopen('.env').read()\nEOF", "cat <<EOF\nx\nEOF\ncat .*",
                    "cat <<EOF\n$(cat .e*)\nEOF"]:
            with self.subTest(blocked=cmd[:30]):
                self.assertEqual(self.bash(cmd).returncode, 2)

    def test_8c_powershell_globs(self):
        self.write(".env", "SECRET=1\n")
        ps = lambda c: self.hook("pre_tool", {"tool_name": "PowerShell", "tool_input": {"command": c}, "cwd": str(self.dir)})
        for cmd in ["Get-Content *", "cat *", "Copy-Item .* C:\\tmp", "Select-String KEY *"]:
            with self.subTest(blocked=cmd):
                self.assertEqual(ps(cmd).returncode, 2)
        for cmd in ['sqlite3 x.db "select count(*) from t"', "Get-ChildItem data -Filter *.parquet"]:
            with self.subTest(allowed=cmd):
                self.assertEqual(ps(cmd).returncode, 0, ps(cmd).stderr)

    def test_9_protected_file_in_powershell_encodings(self):
        for raw in ["﻿data/prod.db\n".encode("utf-8"), "data/prod.db\n".encode("utf-16")]:
            (self.dir / ".forge" / "protected.txt").write_bytes(raw)
            with self.subTest(encoding=raw[:3]):
                r = self.hook("pre_tool", {"tool_name": "Read", "tool_input": {"file_path": str(self.dir / "data" / "prod.db")}})
                self.assertEqual(r.returncode, 2)

    def test_10_non_ascii_output_survives_cp1252_console(self):
        self.write(".forge/journal.md", "Stage: build → slice 2 ✓\n")
        self.write("CLAUDE.md", "x\n" * 90)  # budget warning uses ≤
        out = self.hook("session_start", {"source": "startup"})
        self.assertIn("slice 2", out.stdout)
        self.assertIn("aim", out.stdout)
        self.assertNotIn("failed open", out.stderr)

    def test_11_protected_patterns_match_whole_segments(self):
        self.write(".forge/protected.txt", "prod\n*\n**\nmainnet.example.com\n")
        self.assertEqual(self.bash("npm run build:production && python reproduce.py").returncode, 0)
        self.assertEqual(self.bash("git status").returncode, 0)
        self.assertEqual(self.bash("sqlite3 prod/app.db").returncode, 2)
        self.assertEqual(self.bash("curl https://mainnet.example.com/rpc").returncode, 2)

    def test_12_inherit_checks_checklist_json(self):
        self.write(".forge/plan.md", "# P\n## Inherited lessons\n- [[holdout_discipline]] — x\n")
        self.write(".forge/checklist.json", json.dumps({"slices": [{"id": "s1", "sources": "lessons [[made_up_lesson]]"}]}))
        self.assertIn("made_up_lesson", run([ROOT / "scripts" / "inherit.py", "--check", self.dir]).stdout)

    def test_13_tests_do_not_touch_real_access_log(self):
        real = ROOT / "memory" / "_access.log"
        before = real.read_text(encoding="utf-8") if real.exists() else ""
        run([ROOT / "scripts" / "search.py", "rate limit"])
        after = real.read_text(encoding="utf-8") if real.exists() else ""
        self.assertEqual(before, after)

    def test_protected_list_is_operator_only(self):
        self.write(".forge/protected.txt", "prod.db\n")
        f = str(self.dir / ".forge" / "protected.txt")
        self.assertEqual(self.hook("pre_tool", {"tool_name": "Edit", "tool_input": {"file_path": f}}).returncode, 2)
        self.assertEqual(self.hook("pre_tool", {"tool_name": "Read", "tool_input": {"file_path": f}}).returncode, 0)

    def test_checklist_guard_is_case_insensitive(self):
        self.write(".forge/checklist.json", "{}")
        r = self.hook("pre_tool", {"tool_name": "Write", "tool_input": {"file_path": str(self.dir / ".Forge" / "Checklist.json")}})
        self.assertEqual(r.returncode, 2)

    def test_bash_tick_from_moradin_folder_is_tracked(self):
        fc = self.checklist()
        self.write(".forge/journal.md", "Stage: build\n")
        self.hook("session_start", {"source": "startup"})
        time.sleep(1.1)
        cmd = f'python scripts/forge_check.py tick "{self.dir}" s1'
        run([fc, "tick", self.dir, "s1"])
        self.hook("post_tool", {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(ROOT)})
        r = self.hook("stop", {})
        self.assertEqual(r.returncode, 2)
        self.assertIn("journal", r.stderr)


@unittest.skipUnless(os.name == "nt", "junctions are Windows-only")
class TestJunctionSafeDeletes(Project):
    """Incident 2026-12-18: `git worktree remove --force` on a worktree holding a junction
    data -> <repo>/data emptied the real data folder. Real junctions, real worktrees."""

    def setUp(self):
        super().setUp()
        self.write("data/prices.csv", "x\n")
        self.write("data/cache/c.bin", "x\n")
        self.write("ledgers/l.json", "{}\n")
        self.git("commit", "--allow-empty", "-q", "-m", "init")
        self.base = Path(tempfile.mkdtemp(prefix="moradin_jn_"))
        self.wt = self.base / "proj-wt" / "job1"
        self.git("worktree", "add", "-q", "--detach", str(self.wt))
        self.link = self.wt / "data"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.link), str(self.dir / "data")], capture_output=True, check=True)
        self.scratch = self.base / "scratch" / "out"
        (self.scratch / "sub").mkdir(parents=True)
        (self.scratch / "sub" / "r.txt").write_text("x", encoding="utf-8")

    def tearDown(self):
        for root in (self.base, self.dir):
            for d, dirs, _ in os.walk(root):
                for n in dirs:
                    if getattr(os.lstat(os.path.join(d, n)), "st_file_attributes", 0) & 0x400:  # junction
                        os.rmdir(os.path.join(d, n))  # drop the link, never its target
        self.assertTrue((self.dir / "data" / "prices.csv").exists())  # no test ever touched the real data
        shutil.rmtree(self.base, ignore_errors=True)
        super().tearDown()

    def add_tool(self):
        return self.write("tools/rmtree_safe.py", "# stand-in\n")

    def bash(self, cmd, cwd=None):
        return self.hook("pre_tool", {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(cwd or self.dir)})

    def ps(self, cmd, cwd=None):
        return self.hook("pre_tool", {"tool_name": "PowerShell", "tool_input": {"command": cmd}, "cwd": str(cwd or self.dir)})

    def check(self, blocked, allowed):
        for run_, cmd in blocked:
            with self.subTest(blocked=cmd):
                r = run_(cmd)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("Blocked by Moradin", r.stderr)
        for run_, cmd in allowed:
            with self.subTest(allowed=cmd):
                r = run_(cmd)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_recursive_deletes_of_a_folder_holding_a_junction(self):
        wt, gb = str(self.wt), "/" + str(self.wt)[0].lower() + str(self.wt)[2:].replace("\\", "/")
        self.check(blocked=[
            (self.bash, f"rm -rf {wt}"), (self.bash, f'rm -r "{wt}"'), (self.bash, f"rm -fr {gb}"),
            (self.bash, f"cd {self.wt.parent} && rm -rf job1"), (self.bash, f"echo hi; cd '{self.wt.parent}'; rm -Rf ./job1"),
            (self.bash, f"rm -rf {self.wt.parent}/*"), (self.bash, f"rm -rf {self.base}"),
            (self.bash, f'cmd //c "rmdir /s /q {wt}"'), (self.bash, f"cmd /c rd /S /Q {wt}"),
            (self.bash, f"python -c \"import shutil; shutil.rmtree(r'{wt}')\""),
            (self.bash, f"python - <<'EOF'\nimport shutil\nshutil.rmtree(r'{wt}')\nEOF"),
            (self.bash, f"python -c \"import shutil; p = r'{wt}'; shutil.rmtree(p)\""),
            (self.ps, f"Remove-Item -Recurse -Force {wt}"), (self.ps, f'Remove-Item -LiteralPath "{wt}" -Recurse -Force'),
            (self.ps, f"Remove-Item -Path:{wt} -Recurse"), (self.ps, f"rm -r {wt}"), (self.ps, f"ri {wt} -Rec -Force"),
            (self.ps, f"del -Recurse {wt}"), (self.ps, f"rd /s /q {wt}"), (self.ps, f"rmdir {wt} -Recurse -ErrorAction SilentlyContinue"),
            (self.ps, f"Set-Location {self.wt}; Remove-Item -Recurse -Force ."),
            (self.ps, f"cd {self.wt.parent}; Remove-Item job1 -Recurse"),
            (self.ps, f'powershell -NoProfile -Command "Remove-Item -Recurse -Force {wt}"'),
            (self.ps, f"[System.IO.Directory]::Delete('{wt}', $true)"),
            (self.ps, f"Remove-Item -Recurse {self.base}\\scratch, {wt}"),
        ], allowed=[])

    def test_the_junction_itself_and_paths_through_it(self):
        r = self.ps(f"Remove-Item -Recurse -Force {self.link}")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cmd /c rmdir", r.stderr)
        r = self.bash(f"rm -rf {self.link}/cache")
        self.assertEqual(r.returncode, 2)
        self.assertIn("reached through the junction", r.stderr)

    def test_project_data_and_ledgers(self):
        self.check(blocked=[(self.bash, "rm -rf data/cache"), (self.bash, "rm -rf data"),
                            (self.ps, f"Remove-Item -Recurse {self.dir}\\ledgers"), (self.bash, f"rm -r {self.dir}/data/*")],
                   allowed=[(self.bash, "rm data/prices.csv"), (self.bash, "rm -rf build")])

    def test_allowed_forms(self):
        tool = self.add_tool()
        (self.wt / "build" / "x").mkdir(parents=True)
        self.check(blocked=[], allowed=[
            (self.bash, f"cmd /c rmdir {self.link}"), (self.bash, f'cmd //c rmdir "{self.link}"'), (self.ps, f"cmd /c rmdir {self.link}"),
            (self.bash, f"python tools/rmtree_safe.py {self.wt} --dry-run"), (self.ps, f'python "{tool}" "{self.wt}"'),
            (self.bash, f"python {tool} --check-worktrees --risky-only"),
            (self.bash, f"rm -rf {self.scratch}"), (self.ps, f"Remove-Item -Recurse -Force {self.scratch}"),
            (self.bash, f"cd {self.base} && rm -rf scratch/out scratch"), (self.bash, f"rm -rf {self.scratch}/*"),
            (self.bash, f"python -c \"import shutil; shutil.rmtree(r'{self.scratch}')\""),
            (self.bash, f"rm -rf {self.wt}/build"), (self.ps, f"Remove-Item -Recurse {self.wt}\\build"),  # no link inside
            (self.bash, f"rm -f {self.wt}/README.md"), (self.bash, f"rm {self.link}"),  # not recursive
            (self.bash, 'rm -rf "$TMPDIR/x"'), (self.bash, "rm -rf node_modules"), (self.bash, "grep -r rmtree ."),
            (self.ps, f"Get-ChildItem -Recurse {self.wt}"), (self.bash, f"git rm -r --cached data"),
            (self.bash, "git worktree list"), (self.bash, f"git worktree add ../x"), (self.bash, "git worktree prune --dry-run"),
            (self.bash, f"echo 'rm -rf {self.wt}' > notes.txt"),
        ])

    def test_git_worktree_in_a_repo_with_the_safe_remover(self):
        self.add_tool()
        clean = self.base / "proj-wt" / "job2"
        self.git("worktree", "add", "-q", "--detach", str(clean))
        self.check(blocked=[
            (self.bash, f"git worktree remove --force {self.wt}"), (self.bash, f"git -C {self.dir} worktree remove {self.wt}"),
            (self.bash, f"cd {self.dir} && git worktree remove -f -f '{self.wt}'"), (self.bash, f"git worktree remove {clean}"),
            (self.ps, f'git -C "{self.dir}" worktree remove --force "{self.wt}"'), (self.bash, "git worktree prune"),
            (self.ps, f"git -C {self.dir} worktree prune -v"), (self.bash, f"rm -rf {clean}"),  # clean, but this repo has one path
            (self.bash, f"git worktree remove {clean}", ),
        ], allowed=[])
        r = self.bash(f"git worktree remove {clean}")
        self.assertIn("rmtree_safe.py", r.stderr)
        self.assertIn(str(clean), r.stderr)
        self.assertIn("--dry-run", r.stderr)

    def test_git_worktree_elsewhere_blocks_only_while_a_link_remains(self):
        r = self.bash(f"git worktree remove --force {self.wt}")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cmd /c dir /AL /S", r.stderr)
        self.assertEqual(self.bash("git worktree prune").returncode, 0)
        os.rmdir(self.link)  # what the message says to do
        self.assertEqual(self.bash(f"git worktree remove --force {self.wt}").returncode, 0)
        self.assertEqual(self.bash(f"rm -rf {self.wt}").returncode, 0)

    # ---- round 2 (review of 5b72192) ----

    def junction(self, link, target):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=True)

    def test_worktree_remove_through_any_wrapper_in_a_repo_with_the_tool(self):
        self.add_tool()
        wt, d = str(self.wt), str(self.dir)
        self.check(blocked=[
            (self.ps, f"git status; if ($?) {{ git worktree remove --force {wt} }}"),
            (self.ps, f"foreach ($w in @('{wt}')) {{ git worktree remove --force $w }}"),
            (self.ps, f"'{wt}' | % {{ git worktree remove $_ }}"),
            (self.ps, f"$null = git worktree remove --force {wt}"),
            (self.ps, f"Start-Process git -ArgumentList 'worktree','remove','--force','{wt}' -Wait"),
            (self.ps, f'Start-Process git -ArgumentList "worktree remove {wt}"'),
            (self.bash, f"( git worktree remove --force {wt} )"), (self.bash, f"{{ git worktree remove {wt}; }}"),
            (self.bash, f"env git worktree remove {wt}"), (self.bash, f"GIT_DIR={d}/.git git worktree remove {wt}"),
            (self.bash, f"GIT_TRACE=1 git worktree remove {wt}"), (self.bash, f"timeout 60 git worktree remove {wt}"),
            (self.bash, f"nice -n 5 git worktree remove {wt}"),
            (self.bash, f"bash -lc 'git worktree remove --force {wt}'"),
            (self.bash, f"echo {wt} | xargs -n1 git worktree remove --force"),
            (self.bash, f"python -c \"import subprocess; subprocess.run(['git','worktree','remove','--force',r'{wt}'])\""),
            (self.bash, "git worktree prune --expire now"), (self.bash, "git worktree prune -v"),
            (self.bash, f"cd {self.base} && git -C {d} worktree remove job1"),  # -C repo
            # r3: inside a tool repo, text counts too (accepted false positives; the message says to reword)
            (self.bash, 'echo "git worktree remove x"'), (self.bash, 'grep -rn "worktree remove" .'),
            (self.bash, 'git log --grep "worktree remove"'),
        ], allowed=[
            (self.bash, "git worktree list"), (self.bash, "git worktree add ../x"), (self.bash, "git worktree prune --dry-run"),
            (self.ps, "git worktree prune -n -v"), (self.bash, f"python tools/rmtree_safe.py {wt} --dry-run"),
        ])
        r = self.bash(f"git worktree remove {wt}", cwd=self.base)  # cwd elsewhere: the path's repo has the tool
        self.assertEqual(r.returncode, 2, r.stderr)
        other = Path(tempfile.mkdtemp(prefix="moradin_other_", dir=self.base))
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        self.check(blocked=[(self.bash, f"git -C {other} worktree remove {wt}")],  # the path is this repo's worktree
                   allowed=[(self.bash, f"git -C {other} worktree remove {self.scratch}"),  # -C replaces the cwd
                            (self.ps, f"git -C '{other}' worktree prune")])
        o = lambda run_: (lambda c: run_(c, cwd=other))  # outside a tool repo, text about worktrees is fine
        self.check(blocked=[], allowed=[(o(self.bash), 'echo "git worktree remove x"'), (o(self.bash), 'grep -rn "worktree remove" .'),
                                        (o(self.bash), 'git log --grep "worktree remove"'),
                                        (o(self.bash), "git commit -m 'hooks: worktree guard, worktree remove blocked'")])

    def test_worktree_remove_without_the_tool_blocks_while_a_link_points_out(self):
        wt = str(self.wt)
        self.check(blocked=[(self.bash, f"( git worktree remove --force {wt} )"), (self.bash, f"env GIT_TRACE=1 git worktree remove {wt}"),
                            (self.ps, f"if ($true) {{ git worktree remove --force '{wt}' }}")],
                   allowed=[(self.bash, "git worktree prune"), (self.bash, f"git worktree remove {self.scratch}")])

    def test_wildcard_beyond_the_cap_blocks(self):
        many = self.base / "many"
        for i in range(210):
            (many / f"d{i}").mkdir(parents=True)
        self.check(blocked=[(self.bash, f"rm -rf {many}/*")], allowed=[(self.bash, f"rm -rf {self.scratch}/*")])

    def test_robocopy_mirror_is_a_recursive_delete(self):
        empty = self.base / "empty"
        empty.mkdir()
        self.check(blocked=[
            (self.ps, f"robocopy {empty} {self.wt} /MIR"), (self.bash, f"robocopy.exe {empty} {self.wt} /PURGE /NFL"),
            (self.bash, f'cmd //c "robocopy {empty} {self.wt} /mir"'), (self.ps, f"robocopy {empty} {self.dir}\\data /MIR"),
        ], allowed=[
            (self.ps, f"robocopy {empty} {self.wt} /MIR /XJ"), (self.ps, f"robocopy {empty} {self.wt} /PURGE /XJD"),
            (self.ps, f"robocopy {empty} {self.scratch} /MIR"), (self.ps, f"robocopy {self.scratch} {self.base}\\copy /E"),
        ])

    def test_non_recursive_deletes_through_a_junction_or_in_bulk_in_data(self):
        self.check(blocked=[
            (self.bash, f"rm -f {self.wt}/data/*"), (self.ps, f"Remove-Item {self.wt}\\data\\* -Force"),
            (self.bash, f"rm {self.wt}/data/prices.csv"), (self.bash, f"cmd /c del /q {self.wt}\\data\\prices.csv"),
            (self.bash, "rm data/*.csv"), (self.bash, "rm data/prices.csv ledgers/l.json"),
        ], allowed=[(self.bash, "rm data/prices.csv"), (self.bash, f"rm -f {self.wt}/README.md"), (self.bash, f"rm {self.link}")])

    def test_check_fails_closed(self):
        r = self.hook("pre_tool", {"tool_name": "Bash", "tool_input": {"command": f"rm -rf {self.scratch}"}, "cwd": str(self.dir)})
        self.assertEqual(r.returncode, 0, r.stderr)
        r = run([HOOK, "pre_tool"], stdin=json.dumps({"session_id": self.session, "tool_name": "Bash", "cwd": str(self.dir),
                                                      "tool_input": {"command": f"rm -rf {self.scratch}"}}),
                env={"CLAUDE_PROJECT_DIR": str(self.dir), "MORADIN_DELETE_CHECK_SECONDS": "0"})
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("did not finish", r.stderr)
        for cmd in [f"rm -rf {self.wt}\x00", f"rm -rf {self.base}\\\ud800", f"Remove-Item -Recurse C:\\x\ud800y"]:
            with self.subTest(cmd=repr(cmd)):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("could not be checked", r.stderr)

    def test_small_misses(self):
        spaced = self.base / "my wt"
        spaced.mkdir()
        self.junction(spaced / "data", self.dir / "data")
        gb = lambda p: "/" + str(p)[0].lower() + str(p)[2:].replace("\\", "/")
        wt, unc = str(self.wt), "\\\\localhost\\" + str(self.wt)[0] + "$" + str(self.wt)[2:]
        self.check(blocked=[
            (self.bash, f"cmd.exe /c rd /s/q {wt}"), (self.ps, f"cmd /c rd /S/Q {wt}"),
            (self.ps, f"Push-Location {self.wt.parent}; Remove-Item -Recurse job1"),
            (self.bash, f"rm -rf {gb(self.base)}/my\\ wt"), (self.ps, f"Remove-Item -Recurse -Force {unc}"),
            (self.ps, f"Remove-Item -Recurse -Force \\\\?\\{wt}"),
            (self.bash, f"cd {self.wt.parent} && python -c \"import shutil; from pathlib import Path; shutil.rmtree(Path('job1'))\""),
            (self.bash, f"python -c \"from shutil import rmtree as r; r(r'{wt}')\""),
            (self.bash, f"python - <<'EOF'\nfrom shutil import rmtree as nuke\nnuke(r'{wt}')\nEOF"),
            (self.bash, f"python -c \"import os; os.system(r'rmdir /s /q {wt}')\""),
            (self.bash, f"npx rimraf {wt}"), (self.bash, f"node -e \"require('fs').rmSync('{gb(self.wt)}', {{recursive: true}})\""),
            (self.bash, f"find -L {wt} -delete"), (self.bash, f"find {gb(self.wt)} -follow -name '*.csv' -exec rm -f {{}} +"),
            (self.bash, f"echo {wt} | xargs rm -rf"), (self.bash, f"find {self.wt.parent} -maxdepth 1 -name job1 | xargs -r rm -rf"),
            (self.bash, f"python -c \"import shutil; shutil.rmtree(r'{wt}')\" tools/rmtree_safe.py"),
            (self.bash, f"python tools/rmtree_safe.py --help; rm -rf {wt}"),
        ], allowed=[
            (self.bash, f"find {self.scratch} -name '*.txt' -delete"), (self.bash, f"cd {self.scratch} && find . -name sub | xargs rm -rf"),
            (self.bash, f"npx rimraf {self.scratch}"), (self.bash, f"cmd.exe /c rd /s/q {self.scratch}"),
            (self.ps, f"Push-Location {self.base}; Remove-Item -Recurse scratch"),
        ])

    def test_links_pointing_inside_the_target_are_fine(self):
        proj = self.base / "webapp"
        (proj / "node_modules" / ".pnpm" / "left-pad@1" / "node_modules" / "left-pad").mkdir(parents=True)
        self.junction(proj / "node_modules" / "left-pad", proj / "node_modules" / ".pnpm" / "left-pad@1" / "node_modules" / "left-pad")
        self.check(blocked=[], allowed=[(self.bash, f"rm -rf {proj}/node_modules"), (self.ps, f"Remove-Item -Recurse -Force {proj}"),
                                        (self.bash, f"cd {proj} && rm -rf node_modules")])
        self.junction(proj / "node_modules" / "escape", self.dir / "data")
        self.check(blocked=[(self.bash, f"rm -rf {proj}/node_modules")], allowed=[])

    def test_encoded_and_evaluated_commands(self):
        import base64
        ps_enc = lambda s: base64.b64encode(s.encode("utf-16-le")).decode()
        sh_enc = lambda s: base64.b64encode(s.encode()).decode()
        self.check(blocked=[
            (self.ps, f"powershell -EncodedCommand {ps_enc(f'Remove-Item -Recurse -Force {self.wt}')}"),
            (self.ps, f"pwsh -NoProfile -enc {ps_enc('git worktree remove x')}"),
            (self.bash, f"echo {sh_enc(f'rm -rf {self.wt}')} | base64 -d | bash"),
            (self.ps, "iex \"Remove-Item -Recurse $p\""), (self.bash, 'eval "rm -rf $X"'),
            (self.ps, "Invoke-Expression ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + sh_enc("rd /s /q x") + "')))"),
        ], allowed=[
            (self.ps, f"powershell -EncodedCommand {ps_enc('Get-Date')}"), (self.ps, "Invoke-Expression 'Get-Date'"),
            (self.bash, f"echo {sh_enc('hello world')} | base64 -d"),
        ])

    def test_heredocs_read_as_text_pass_and_fed_to_a_shell_block(self):
        self.add_tool()
        wt = str(self.wt)
        self.check(blocked=[
            (self.bash, f"bash <<'EOF'\nrm -rf {wt}\nEOF"), (self.bash, f"cat <<'EOF' | bash\ngit worktree remove {wt}\nEOF"),
            (self.bash, f"python - <<EOF\nimport shutil\nshutil.rmtree(r'{wt}')\nEOF"),
            # r3: in a tool repo a heredoc saying worktree remove/prune is blocked even when read as text
            (self.bash, f"git commit -q -F - <<'EOF'\nblock rm -rf {wt}, base64 -d | bash, git worktree remove/prune\nEOF"),
            (self.bash, f"cat > notes.md <<'EOF'\ngit worktree prune\nrm -rf {wt}\nEOF"),
        ], allowed=[
            (self.bash, f"git commit -q -F - <<'EOF'\nblock rm -rf {wt}, base64 -d | bash\nEOF"),
            (self.bash, f"cat > notes.md <<'EOF'\nrm -rf {wt}\nEOF"),
        ])
        other = Path(tempfile.mkdtemp(prefix="moradin_other_", dir=self.base))
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        self.check(blocked=[], allowed=[
            (lambda c: self.bash(c, cwd=other), "git commit -q -F - <<'EOF'\nblock base64 -d | bash, git worktree remove/prune\nEOF"),
            (lambda c: self.bash(c, cwd=other), "cat > notes.md <<'EOF'\ngit worktree prune\nrm -rf build\nEOF"),
        ])

    def test_no_false_positives(self):
        for name in ("node_modules/a/b", "__pycache__", "build/out"):
            (self.dir / name).mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="moradin_fp_"))
        (tmp / "f.txt").write_text("x", encoding="utf-8")
        try:
            self.check(blocked=[], allowed=[
                (self.bash, "rm -rf node_modules"), (self.bash, "rm -rf __pycache__ build"), (self.bash, f"rm -rf {self.scratch}"),
                (self.bash, "find . -name __pycache__ -prune -exec rm -rf {} +"),
                (self.ps, f"Remove-Item {tmp}\\f.txt"), (self.ps, f"Remove-Item -Recurse -Force {tmp}"),
                (self.ps, f"Remove-Item {tmp}\\*.txt -Force"), (self.bash, "git rm -r --cached build"),
                (self.bash, "git worktree list"), (self.bash, "git worktree add ../y"), (self.bash, "git worktree prune --dry-run"),
                (self.bash, "docker rm -f web"), (self.bash, "npm rm left-pad"), (self.bash, "grep -rn 'rm -rf' ."),
                (self.bash, "echo 'robocopy a b /MIR'"), (self.ps, "Select-String -Pattern 'Remove-Item -Recurse' -Path *.md"),
                (self.bash, "find . -name '*.py'"), (self.bash, "python -c \"print('rmtree')\""),
            ])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---- round 3 (review of 9852ffe): blanket rules on the raw text ----

    def other_repo(self):
        other = Path(tempfile.mkdtemp(prefix="moradin_other_", dir=self.base))
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        return other

    def test_robocopy_mirror_in_any_spelling_and_wrapper(self):
        empty, wt, scratch = self.base / "empty", str(self.wt), str(self.scratch)
        empty.mkdir()
        self.check(blocked=[
            (self.bash, f"robocopy {empty} {wt} //MIR"), (self.bash, f"robocopy {empty} {wt} -MIR"),
            (self.bash, f"robocopy {empty} {wt} //PURGE"), (self.bash, f"robocopy.exe {empty} {wt} -purge /NFL"),
            (self.ps, f"ROBOCOPY {empty} {wt} /Mir /R:0"), (self.ps, f"Invoke-Command {{ robocopy {empty} {wt} /MIR }}"),
            (self.ps, f"Start-Job {{ robocopy {empty} {wt} /MIR }}"),
            (self.ps, f"& ([scriptblock]::Create('robocopy {empty} {wt} /MIR'))"),
            (self.ps, "robocopy $src $dst /MIR"), (self.ps, f"robocopy {empty} /MIR"),  # destination unreadable
            (self.bash, f"cd {wt} && robocopy {empty} . /MIR"),  # relative after a cd
            (self.bash, f"cat > m.cmd <<'EOF'\nrobocopy {empty} {wt} /MIR\nEOF"),
            (self.ps, f"robocopy {empty} {wt} /MIR /XJF"),  # file junctions only: not enough
        ], allowed=[
            (self.bash, f"robocopy {empty} {wt} //MIR //XJ"), (self.bash, f"robocopy {empty} {wt} -MIR -XJD"),
            (self.bash, f"robocopy {empty} {scratch} //MIR"), (self.ps, f"robocopy {empty} {self.base}\\new -MIR"),
            (self.ps, f"Invoke-Command {{ robocopy {empty} {scratch} /MIR }}"), (self.ps, f"robocopy {empty} {wt} /E"),
            (self.bash, "echo 'robocopy a b /MIR'"),
        ])

    def test_write_then_run_and_obfuscated_subcommands_in_a_tool_repo(self):
        self.add_tool()
        wt, d = str(self.wt), str(self.dir)
        self.check(blocked=[
            (self.bash, f"cat > x.sh <<'EOF'\ngit worktree remove --force {wt}\nEOF\nbash x.sh"),
            (self.bash, f"printf 'git worktree remove --force %s\\n' {wt} > x.sh && bash x.sh"),
            (self.bash, "printf 'git worktree prune' > x.sh"), (self.ps, "Set-Content x.ps1 'git worktree prune'"),
            (self.bash, f"git worktree 're''move' {wt}"), (self.bash, f"git worktree re\\move {wt}"),
            (self.bash, f"git worktree $X {wt}"), (self.ps, f"git worktree ('re'+'move') {wt}"),
            (self.ps, f"$s = 'rem' + 'ove'; git worktree $s {wt}"), (self.bash, "git config alias.wr 'worktree remove'"),
            (self.bash, "git commit -m 'note: worktree remove is blocked'"),  # accepted false positive in a tool repo
        ], allowed=[
            (self.bash, "git worktree list --porcelain"), (self.bash, "git worktree add -b job/x ../x"),
            (self.bash, "git worktree prune --dry-run"), (self.bash, f"git worktree lock {wt}"),
            (self.bash, f"git worktree repair"), (self.bash, f"python tools/rmtree_safe.py {wt} --dry-run"),
            (self.bash, "git commit -m 'hooks: junction guard'"), (self.bash, "rm -rf node_modules __pycache__ build dist"),
        ])
        other = self.other_repo()
        o = lambda c: self.bash(c, cwd=other)
        self.check(blocked=[
            (o, f"git -C {self.base} -C proj-wt/job1 worktree prune"),  # stacked -C lands in the tool repo's worktree
            (o, "git worktree 're''move' x"),  # outside too: an obfuscated subcommand can't be judged
        ], allowed=[
            (o, f"git worktree remove {self.scratch}"), (o, "git commit -m 'worktree remove: worktree stuff'"),
            (o, "printf 'git worktree remove x' > notes.txt"),
        ])

    def test_write_and_edit_of_worktree_removal_text(self):
        self.add_tool()
        w = lambda path, text: self.tool("Write", file_path=str(path), content=text)
        e = lambda path, text: self.tool("Edit", file_path=str(path), old_string="a", new_string=text)
        me = lambda path, text: self.tool("MultiEdit", file_path=str(path), edits=[{"old_string": "a", "new_string": text}])
        outside = Path.home() / "moradin_r3_never_written" / "notes.md"  # not a temp folder, no tool: never written
        for name, r in [("write in tool repo", w(self.dir / "x.sh", f"git worktree remove --force {self.wt}\n")),
                        ("edit in tool repo", e(self.dir / "tools" / "x.ps1", "git worktree prune")),
                        ("multiedit in a worktree", me(self.wt / "x.sh", "git worktree remove x")),
                        ("write in temp", w(self.scratch / "x.sh", "git worktree remove x"))]:
            with self.subTest(blocked=name):
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("reword", r.stderr)
        for name, r in [("other words", w(self.dir / "x.sh", "git worktree list\n")),
                        ("outside", w(outside, "git worktree remove x"))]:
            with self.subTest(allowed=name):
                self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(outside.exists())

    def test_find_judges_only_what_it_can_reach(self):
        wt, cache = str(self.wt), self.link / "cache"
        self.check(blocked=[
            (lambda c: self.bash(c, cwd=self.wt), "find -L . -name '*.pyc' -delete"),
            (lambda c: self.bash(c, cwd=self.wt), "find . -follow -name x -exec rm -rf {} +"),
            (self.bash, f"find {self.link} -name '*.csv' -delete"), (self.bash, f"find {cache} -delete"),
            (self.bash, f"find . -name x -exec rm -rf {wt} \\;"),  # a literal path given to rm
        ], allowed=[
            (lambda c: self.bash(c, cwd=self.wt), "find . -name '*.pyc' -delete"),
            (lambda c: self.bash(c, cwd=self.wt), "find . -name __pycache__ -prune -exec rm -rf {} +"),
            (self.bash, f"find {wt} -name '*.tmp' -delete"), (self.bash, f"find {self.scratch} -delete"),
        ])

    def test_powershell_pipeline_and_script_block_deletes(self):
        wt, scratch = str(self.wt), str(self.scratch)
        self.check(blocked=[
            (self.ps, f"Get-ChildItem {wt} | Remove-Item -Recurse -Force"), (self.ps, f"gci -Path '{wt}' | ri -Recurse"),
            (self.ps, f'"{wt}" | Remove-Item -Recurse'), (self.ps, f"(Get-Item '{wt}').Delete($true)"),
            (self.ps, f"Invoke-Command {{ Remove-Item -Recurse -Force {wt} }}"), (self.ps, f"Start-Job {{ Remove-Item -Recurse {wt} }}"),
            (self.ps, f"Invoke-Command -ScriptBlock {{ Remove-Item -Recurse {wt} }}"),
        ], allowed=[
            (self.ps, "Get-ChildItem -Filter *.tmp | Remove-Item"), (self.ps, f"Get-ChildItem {scratch} | Remove-Item -Recurse"),
            (self.ps, f"(Get-Item {scratch}).Delete($true)"), (self.ps, f"Start-Job {{ Remove-Item -Recurse {scratch} }}"),
            (self.ps, f"Get-ChildItem {wt} -Filter *.tmp | Remove-Item"),
        ])

    # ---- junctionhook2 (redesign): adjacent words, parsed subcommands, scripts only ----

    def test_ordinary_work_in_a_tool_repo_passes(self):
        """The false positives that sank r3, with a realistic tool repo as cwd."""
        self.add_tool()
        wt = str(self.wt)
        heredoc = ("git commit -q -F - <<'EOF'\nhooks: worktree guard\n\nremove the old blanket rule; "
                   "prune stays dry-run only\nEOF")
        self.check(blocked=[], allowed=[
            (self.bash, 'git commit -m "worktree guard: remove dead code"'),
            (self.bash, 'git commit -m "tools: rmtree_safe worktree checks; remove dead flag"'),
            (self.ps, "git commit -m 'tools: rmtree_safe worktree checks; remove dead flag'"),
            (self.bash, heredoc), (self.bash, 'git log --grep "worktree"'), (self.ps, 'git log --oneline --grep "worktree"'),
            (self.bash, 'gh pr create --title "worktree tooling" --body "remove legacy"'),
            (self.bash, "git worktree add -b job/x ../x"), (self.ps, f'git -C "{self.dir}" worktree add ../x'),
            (self.bash, 'python -m pytest -k "remove"'), (self.bash, "git worktree list"), (self.ps, "git worktree list --porcelain"),
            (self.bash, "npm remove x"), (self.bash, "git worktree add ../x && git remote prune origin"),
            (self.bash, f'git worktree lock --reason "remove later" {wt}'), (self.bash, "git worktree prune --dry-run"),
            (self.bash, "git worktree -h"), (self.bash, f"git -c core.quotepath=off --no-pager worktree list"),
        ])

    def test_notes_and_the_tool_itself_may_say_it(self):
        self.add_tool()
        w = lambda path, text: self.tool("Write", file_path=str(path), content=text)
        e = lambda path, text: self.tool("Edit", file_path=str(path), old_string="a", new_string=text)
        say = "git worktree remove --force x\ngit worktree prune\nrobocopy a b /MIR\n"
        for name, r in [("journal", w(self.dir / ".forge" / "journal.md", say)), ("CLAUDE.md", w(self.dir / "CLAUDE.md", say)),
                        ("backlog", e(self.dir / ".forge" / "backlog.md", say)), ("txt in temp", w(self.scratch / "n.txt", say)),
                        ("rst", w(self.dir / "docs" / "n.rst", say)), ("upper-case .MD", w(self.dir / "NOTES.MD", say)),
                        ("the tool itself", e(self.dir / "tools" / "rmtree_safe.py", 'print("then: git worktree prune")')),
                        ("robocopy with /XJ", w(self.dir / "m.ps1", "robocopy a b /MIR /XJ\n"))]:
            with self.subTest(allowed=name):
                self.assertEqual(r.returncode, 0, r.stderr)
        for name, r in [("other .py", e(self.dir / "tools" / "other.py", 'os.system("git worktree prune")')),
                        ("no extension", w(self.dir / "Makefile", "clean:\n\tgit worktree remove x\n")),
                        ("robocopy in .ps1", w(self.dir / "m.ps1", "robocopy a b /MIR\n")),
                        ("robocopy -purge in .cmd", w(self.scratch / "m.cmd", "robocopy a b -purge\n")),
                        ("robocopy in a variable", w(self.dir / "m.ps1", '$o = "/MIR"\nrobocopy a b $o\n')),
                        ("upper-case .PS1", w(self.dir / "X.PS1", "git worktree remove x")),
                        # follow-up: every file but a note can be run
                        ("package.json", w(self.dir / "package.json", '{"scripts": {"clean": "git worktree prune"}}')),
                        ("yml", w(self.dir / ".github" / "x.yml", "run: git worktree remove x\n")),
                        ("toml", w(self.dir / "Taskfile.toml", 'clean = "robocopy a b /MIR"\n')),
                        ("bash", w(self.dir / "x.bash", "git worktree remove x")), ("zsh", w(self.dir / "x.zsh", "git worktree prune")),
                        ("git hook", w(self.dir / ".git" / "hooks" / "pre-commit", "git worktree prune\n")),
                        ("a tool of the same name elsewhere", w(self.dir / "scripts" / "rmtree_safe.py", "git worktree prune")),
                        ("same name in temp", w(self.scratch / "rmtree_safe.py", "git worktree remove x"))]:
            with self.subTest(blocked=name):
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("reword", r.stderr)

    def test_adjacent_words_and_parsed_subcommands_in_a_tool_repo(self):
        self.add_tool()
        wt = str(self.wt)
        self.check(blocked=[
            (self.bash, f"git worktree remove {wt}"), (self.bash, f"git worktree \\\nremove {wt}"),
            (self.bash, "echo `git worktree` remove"), (self.bash, "x=\"worktree\"+\"remove\""),
            (self.bash, f'git work""tree remove {wt}'), (self.bash, f"git 'work''tree' remove {wt}"),
            (self.bash, f"git $W remove {wt}"), (self.bash, f"git $(echo worktree) remove {wt}"),
            (self.bash, f'git worktree "rem"ove {wt}'), (self.bash, f"git -c core.x=1 --no-pager -C . worktree rem''ove {wt}"),
            (self.bash, f"git --git-dir=.git worktree prune -v"), (self.bash, f"\\git worktree re\\move {wt}"),
            (self.ps, f"git worktree re`move {wt}"), (self.ps, f"Start-Process git -ArgumentList 'worktree',('re'+'move'),'{wt}'"),
            (self.ps, f"Start-Process -FilePath git -ArgumentList \"worktree $op {wt}\""),
            (self.bash, f"python -c \"import subprocess; subprocess.run(['git','worktree','re'+'move',r'{wt}'])\""),
            (self.bash, f"bash -c \"git worktree 're''move' {wt}\""),
        ], allowed=[
            (self.bash, "git worktree prune -n"), (self.ps, "git worktree prune --dry-run -v"),
            (self.bash, "git worktree prune -nv"), (self.ps, "git worktree prune -vn"), (self.bash, "git -C . worktree prune -v -nv"),
            (self.bash, f"git worktree move {wt} {self.base}\\moved"), (self.bash, f"git worktree unlock {wt}"),
        ])
        r = self.bash(f"git work''tree remove {wt}")
        self.assertIn("rmtree_safe.py", r.stderr)

    def test_robocopy_destination_must_be_one_clean_word(self):
        empty, wt, scratch, b = self.base / "empty", str(self.wt), str(self.scratch), self.base
        empty.mkdir()
        self.check(blocked=[
            (self.ps, f'Start-Process robocopy -ArgumentList "{empty}","{wt}","/MIR"'),
            (self.ps, f"Start-Process robocopy -ArgumentList '.\\empty','{scratch}','/MIR'"),  # even toward scratch: unreadable
            (self.bash, f"python -c \"import subprocess; subprocess.run(['robocopy', r'{empty}', r'{wt}', '/MIR'])\""),
            (self.ps, f'$o="/MIR"; $r="robocopy"; & $r {empty} {wt} $o'),
            (self.bash, f"o=/MIR; r=robocopy; $r {empty} {wt} $o"),
            (self.ps, f"robocopy {empty} ({wt}) /MIR"), (self.ps, f"robocopy {empty} {b}\\new,x /MIR"),
            (self.bash, f"robocopy {empty} {wt} /MIR # /XJ"), (self.ps, f"robocopy {empty} {wt} /MIR # /XJ"),
            (self.bash, f"robocopy {self.wt} {b}\\moved /MOVE"), (self.bash, f"robocopy {self.wt} {b}\\moved //MOV"),
            (self.bash, f"robocopy $src {b}\\moved /MOVE"),
            (lambda c: self.bash(c, cwd=self.other_repo()), f"robocopy {empty} {wt} /JOB:nightly"),  # toward a worktree
        ], allowed=[
            (self.bash, f"robocopy {empty} {b}\\new /MIR"), (self.bash, f'robocopy "{empty}" "{b}\\new dir" /MIR'),
            (self.bash, f"robocopy {empty} {scratch} /MIR"), (self.bash, f"robocopy {empty} {wt} /MIR /XJ # mirror"),
            (self.bash, f"robocopy {self.scratch} {b}\\moved /MOVE"), (self.bash, f"robocopy {self.wt} {b}\\moved /MOVE /XJ"),
            (self.bash, f"robocopy {self.scratch} {b}\\copy /E; robocopy {empty} {b}\\new /MIR /XJ"),
            (lambda c: self.bash(c, cwd=self.other_repo()), f"robocopy {empty} {scratch} /JOB:nightly"),
            (self.bash, f"robocopy {empty} {wt} /JOB:nightly /XJ"),
        ])
        self.add_tool()
        self.check(blocked=[(self.bash, f"robocopy {empty} {scratch} /JOB:nightly")], allowed=[])  # tool repo

    @unittest.skipUnless(TOOL_REPO.joinpath(*SAFE_REMOVER.split("/")).is_file(), "set MORADIN_TEST_TOOL_REPO to a real tool repo checkout")
    def test_ordinary_work_with_a_real_tool_repo_as_cwd(self):
        """JSON-only: the hook reads the repo's paths, nothing is run or written there."""
        in_repo = lambda run_: (lambda c: run_(c, cwd=TOOL_REPO))
        self.check(blocked=[(in_repo(self.bash), "git worktree remove x"), (in_repo(self.bash), "git worktree prune")], allowed=[
            (in_repo(run_), c) for run_, c in [
                (self.bash, 'git commit -m "worktree guard: remove dead code"'),
                (self.bash, 'git commit -m "tools: rmtree_safe worktree checks; remove dead flag"'),
                (self.bash, "git commit -q -F - <<'EOF'\nhooks: worktree guard\n\nremove the old flag\nEOF"),
                (self.bash, 'git log --grep "worktree"'), (self.bash, 'gh pr create --title "worktree tooling" --body "remove legacy"'),
                (self.bash, "git worktree add ../app-wt/x"), (self.bash, 'python -m pytest -k "remove"'),
                (self.bash, "git worktree list"), (self.bash, "npm remove x"),
                (self.bash, "git worktree add ../app-wt/x && git remote prune origin"),
                (self.bash, 'git worktree lock --reason "remove later" ../app-wt/x'), (self.ps, "git worktree list"),
            ]])
        w = lambda name, text: self.tool("Write", file_path=str(TOOL_REPO / name), content=text)
        for name in (".forge/journal.md", "CLAUDE.md", ".forge/backlog.md"):
            with self.subTest(write=name):
                self.assertEqual(w(name, "then git worktree remove x\n").returncode, 0)
        r = self.tool("Edit", file_path=str(TOOL_REPO / "tools" / "rmtree_safe.py"), old_string="a", new_string="git worktree prune")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(w("x.sh", "git worktree remove x\n").returncode, 2)

    def test_a_non_number_check_time_is_ignored(self):
        for value in ("abc", "6s", ""):
            env = {"CLAUDE_PROJECT_DIR": str(self.dir), "MORADIN_DELETE_CHECK_SECONDS": value}
            go = lambda c: run([HOOK, "pre_tool"], env=env, stdin=json.dumps(
                {"session_id": self.session, "tool_name": "Bash", "cwd": str(self.dir), "tool_input": {"command": c}}))
            with self.subTest(value=value):
                r = go(f"rm -rf {self.scratch}")
                self.assertEqual(r.returncode, 0, r.stderr)
                r = go(f"rm -rf {self.wt}")
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertNotIn("did not finish", r.stderr)

    def test_fast(self):
        t = time.monotonic()
        self.bash(f"cd {self.base} && rm -rf {self.wt}; git worktree remove {self.wt}")
        self.assertLess(time.monotonic() - t, 5)


class TestNoKillByName(Project):
    """Incident 2026-12-19: `taskkill /F /IM python.exe`, meant for one stuck test, killed every
    Python process on the PC. Stopping by name is blocked; stopping by PID is allowed."""

    BASH_BLOCKED = [
        "taskkill /F /IM python.exe", "taskkill //F //IM python.exe", "TASKKILL /im node.exe /f",
        "taskkill -f -im claude.exe", "taskkill /IM python*", "/c/Windows/System32/taskkill.exe //IM node.exe //F",
        'taskkill /F /FI "IMAGENAME eq python.exe"', 'taskkill /FI "PID ne 1234"', "TaskKill /F /T /Im Python.EXE",
        "cd /tmp && taskkill /F /IM python.exe", "sleep 1; taskkill /f /im python.exe || true",
        'cmd /c "taskkill /F /IM python.exe"', "cmd //c taskkill /IM node.exe",
        "pkill python", "pkill -f pytest", "PKILL -9 node", "killall node", "/usr/bin/pkill -f x", "sudo killall python3",
        "kill $(pgrep python)", "kill -9 `pidof node`", "pgrep -f pytest | xargs kill", "pgrep python | xargs -r kill -9",
        "ps aux | grep python | awk '{print $2}' | xargs kill",
        'powershell -Command "Stop-Process -Name python -Force"', "powershell -c \"Get-Process python | Stop-Process\"",
        "pwsh -NoProfile -c 'spps -n node'",
        "wmic process where name='python.exe' delete", 'wmic process where "name like \'%python%\'" call terminate',
        "WMIC Process Where Name=\"node.exe\" Delete",
        "python -c \"import subprocess; subprocess.run(['taskkill', '/F', '/IM', 'python.exe'])\"",
        "python -c \"import os; os.system('pkill -f pytest')\"",
        "python -c \"import psutil; [p.kill() for p in psutil.process_iter() if p.name() == 'python.exe']\"",
        "python - <<'EOF'\nimport subprocess\nsubprocess.run('taskkill /F /IM python.exe')\nEOF",
    ]
    PS_BLOCKED = [
        "taskkill /F /IM python.exe", "taskkill.exe /im node.exe", "Stop-Process -Name python", "stop-process -name python -Force",
        "Stop-Process -Name python,node", "Stop-Process -n python", "Stop-Process -ProcessName node", "spps -Name claude",
        "SPPS -nam node", "kill -Name python", "kill -n python", "Stop-Process -Name:python",
        "Get-Process python | Stop-Process", "Get-Process -Name python | Stop-Process -Force", "gps node | spps",
        "ps python | kill", "Get-Process | Where-Object { $_.Name -like 'python*' } | Stop-Process",
        "Get-Process python* | ForEach-Object { $_.Kill() }", "(Get-Process python).Kill()",
        "Stop-Process -InputObject (Get-Process python)", "$p = Get-Process python; Stop-Process -Id $p.Id",
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Invoke-CimMethod -MethodName Terminate",
        "Get-WmiObject Win32_Process -Filter \"Name='node.exe'\" | ForEach-Object { $_.Terminate() }",
        "Get-CimInstance Win32_Process | Where-Object Name -eq 'python.exe' | Remove-CimInstance",
        "wmic process where name='python.exe' delete", "if ($true) { Stop-Process -Name python }",
        "cmd /c taskkill /F /IM python.exe", "Start-Process taskkill -ArgumentList '/F','/IM','python.exe'",
    ]
    BASH_ALLOWED = [
        "taskkill /PID 1234 /T /F", "taskkill //PID 1234 //T //F", "taskkill /F /PID 1234 /PID 5678",
        'taskkill /FI "PID eq 1234" /F', "kill 1234", "kill -9 1234", "kill -s KILL 1234", "kill -n 9 1234", "kill %1",
        "kill $MY_PID", "tasklist | findstr python", "ps aux | grep python", "pgrep -f pytest", "docker ps; docker kill web",
        "ps aux | grep pytest; kill -9 4321", 'git commit -m "hooks: block taskkill /IM python.exe and pkill"',
        "echo 'never run taskkill /F /IM python.exe'", "grep -rn 'Stop-Process -Name' hooks",
        "git commit -F - <<'EOF'\nhooks: block taskkill /F /IM python.exe, pkill, Get-Process python | Stop-Process\nEOF",
        "cat > notes.md <<'EOF'\nkillall node\nEOF", "python -m unittest discover -s tests", "git log --grep pkill",
        "skill_check --im foo", "npm run kill-port",
        'git checkout -q main && git merge --no-ff job/x -m "merge x: block taskkill /IM, Stop-Process -Name, pkill"',
    ]
    PS_ALLOWED = [
        "Stop-Process -Id 1234", "Stop-Process -Id 1234 -Force", "stop-process -id 1234,5678", "spps -Id 42",
        "Stop-Process 1234", "kill -Id 1234", "kill 1234", "Get-Process -Id 1234 | Stop-Process",
        "Get-Process python", "Get-Process python | Select-Object Id, StartTime, CommandLine",
        "Get-Process python; Stop-Process -Id 4321 -Force", "taskkill /PID 1234 /T /F",
        "Get-CimInstance Win32_Process -Filter \"ProcessId=1234\" | Invoke-CimMethod -MethodName Terminate",
        "wmic process where processid=1234 delete", 'wmic process where "ProcessId=1234" call terminate',
        "Write-Host 'Stop-Process -Name python is blocked'", 'git commit -m "block taskkill /IM and Stop-Process -Name"',
        "Select-String -Path hooks/*.py -Pattern 'pkill'", "Get-ChildItem -Name", "Stop-Process -Id $proc.Id",
        "git commit -m @'\nhooks: block taskkill /F /IM python.exe\nand Stop-Process -Name\n'@",
        "Get-Process -Name python | Format-Table Id, CPU",
    ]

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "hooks"))
        import forge_hooks
        cls.check = staticmethod(forge_hooks.kill_by_name)

    def test_by_name_blocked(self):
        for shell, cases in (("bash", self.BASH_BLOCKED), ("powershell", self.PS_BLOCKED)):
            for c in cases:
                with self.subTest(shell=shell, cmd=c):
                    self.assertIsNotNone(self.check(c, shell))

    def test_by_pid_and_text_allowed(self):
        for shell, cases in (("bash", self.BASH_ALLOWED), ("powershell", self.PS_ALLOWED)):
            for c in cases:
                with self.subTest(shell=shell, cmd=c):
                    self.assertIsNone(self.check(c, shell))

    def test_through_the_hook(self):
        for tool, c in (("Bash", "taskkill /F /IM python.exe"), ("PowerShell", "Get-Process python | Stop-Process"),
                        ("PowerShell", "Stop-Process -Name node")):
            with self.subTest(tool=tool, cmd=c):
                r = self.tool(tool, command=c)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("Blocked by Moradin: stops processes by name, which kills other sessions' work too. "
                              "Stop only your own process by its PID (taskkill /PID n /T, Stop-Process -Id n).", r.stderr)
        for tool, c in (("Bash", "taskkill /PID 1234 /T /F"), ("PowerShell", "Stop-Process -Id 1234"),
                        ("Bash", "kill 1234")):
            with self.subTest(tool=tool, cmd=c):
                self.assertEqual(self.tool(tool, command=c).returncode, 0)


class TestMemoryScripts(unittest.TestCase):
    def test_audit_has_no_errors(self):
        r = run([ROOT / "scripts" / "audit.py"])
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])

    def test_audit_flags_memory_about_code_that_is_gone(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import audit
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            moradin, projects = d / "moradin", d / "siblings"
            for p in ("projects/alpha", "projects/beta", "memory/lessons"):
                (moradin / p).mkdir(parents=True)
            (projects / "Alpha" / "src").mkdir(parents=True)
            (projects / "Alpha" / "src" / "here.py").write_text("", encoding="utf-8")
            fm = "---\nname: {0}\ndescription: x\ntopics: [arch]\napplies_to: [{1}]\ntype: lesson\n---\n{2}\n"
            files = []
            for name, tags, body in [("ok", "alpha", "`src/here.py`"), ("moved", "alpha", "`src/gone.py`"),
                                     ("dead", "beta", "`src/x.py`"), ("generic", "universal", "`tests/t.py`")]:
                f = moradin / "memory" / "lessons" / f"{name}.md"
                f.write_text(fm.format(name, tags, body), encoding="utf-8")
                files.append(f)
            old = audit.MORADIN_ROOT
            audit.MORADIN_ROOT, os.environ["MORADIN_PROJECTS_ROOT"] = moradin, str(projects)
            try:
                found = {i["file"].split("/")[-1]: i["msg"] for i in audit.stale_project_refs(files)}
            finally:
                audit.MORADIN_ROOT = old
                del os.environ["MORADIN_PROJECTS_ROOT"]
            self.assertEqual(set(found), {"moved.md", "dead.md"})
            self.assertIn("src/gone.py", found["moved.md"])
            self.assertIn("folder is gone", found["dead.md"])

    def test_budget_counts_only_open_slices(self):
        d = Path(tempfile.mkdtemp())
        (d / ".forge").mkdir()
        sl = [{"id": f"s{i}", "passes": True} for i in range(30)] + [{"id": "o1", "passes": False}]
        (d / ".forge" / "checklist.json").write_text(json.dumps({"slices": sl}), encoding="utf-8")
        r = run([ROOT / "scripts" / "budget.py", d])
        self.assertNotIn("FAIL", r.stdout)
        sl += [{"id": f"o{i}", "passes": False} for i in range(2, 20)]
        (d / ".forge" / "checklist.json").write_text(json.dumps({"slices": sl}), encoding="utf-8")
        r = run([ROOT / "scripts" / "budget.py", d])
        self.assertIn("open build slices", r.stdout)

    def test_moradin_within_hard_budget(self):
        r = run([ROOT / "scripts" / "budget.py", ROOT])
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_inherit_check(self):
        with tempfile.TemporaryDirectory() as d:
            forge = Path(d) / ".forge"
            forge.mkdir()
            (forge / "plan.md").write_text("# P\n## Inherited lessons\n- [[rehydrate_contract_state]] — x\n", encoding="utf-8")
            self.assertEqual(run([ROOT / "scripts" / "inherit.py", "--check", d]).returncode, 0)
            (forge / "plan.md").write_text("# P\n## Inherited lessons\n- [[no_such_lesson]] — x\n", encoding="utf-8")
            self.assertEqual(run([ROOT / "scripts" / "inherit.py", "--check", d]).returncode, 1)
            (forge / "plan.md").write_text("# P\n## Milestones\n", encoding="utf-8")
            self.assertEqual(run([ROOT / "scripts" / "inherit.py", "--check", d]).returncode, 1)

    def test_every_plan_link_in_skills_resolves(self):
        names = {p.stem for p in (ROOT / "memory").rglob("*.md")}
        import re
        for skill in (ROOT / "skills").glob("*/SKILL.md"):
            for link in re.findall(r"\[\[([a-z0-9_\-]+)\]\]", skill.read_text(encoding="utf-8")):
                if link in ("name", "link", "lesson_name"):
                    continue  # format placeholders in instructions
                with self.subTest(skill=skill.parent.name, link=link):
                    self.assertIn(link, names)

    def test_skill_frontmatter(self):
        import re
        for skill in (ROOT / "skills").glob("*/SKILL.md"):
            text = skill.read_text(encoding="utf-8")
            with self.subTest(skill=skill.parent.name):
                m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
                self.assertIsNotNone(m)
                self.assertRegex(m.group(1), rf"(?m)^name: {skill.parent.name}$")
                self.assertRegex(m.group(1), r"(?m)^description: .{20,}")
                self.assertLess(len(text.splitlines()), 500)

    def test_templates_parse(self):
        json.loads((ROOT / "templates" / "forge" / "checklist.json").read_text(encoding="utf-8"))
        json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        kit = json.loads((ROOT / "templates" / "forge" / "harness" / "settings.json").read_text(encoding="utf-8"))
        deny = kit["permissions"]["deny"]
        for rule in ("Read(/.env)", "Bash(git clean *)", "Bash(git checkout .)", "Bash(gh pr merge *)"):
            self.assertIn(rule, deny)
        self.assertTrue(kit["hooks"]["Stop"][0]["hooks"][0]["command"].startswith("bash "),
                        "shell form, so Git Bash runs it on Windows (args form finds WSL's bash)")
        self.assertNotIn("Edit(/scripts/check.sh)", deny, "the kit is fingerprinted, not locked")
        self.assertIn("Bash(git push --force*)", deny)
        for r in deny:
            if r.startswith("Bash("):
                self.assertIn("PowerShell(" + r[5:], deny, "every Bash rule needs its PowerShell twin on Windows")


class TestCapacity(unittest.TestCase):
    """scripts/capacity.py: the parallel-agent cap is measured from the machine."""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import capacity
        self.c = capacity
        self.GB = capacity.GB

    def test_ram_bound(self):
        # 32 GB, 16 free: may use up to 70% = 22.4, so 6.4 GB headroom -> 6 agents at 1 GB
        n, why = self.c.slots(32 * self.GB, 16 * self.GB, 16)
        self.assertEqual(n, 6)
        self.assertIn("RAM", why)

    def test_cpu_bound_leaves_a_core(self):
        n, why = self.c.slots(256 * self.GB, 250 * self.GB, 4)
        self.assertEqual(n, 3)
        self.assertIn("CPU", why)

    def test_over_ceiling_means_one_at_a_time(self):
        n, why = self.c.slots(32 * self.GB, 4 * self.GB, 16)
        self.assertEqual(n, 1)
        self.assertIn("one at a time", why)

    def test_heavier_agents_get_fewer_slots(self):
        self.assertEqual(self.c.slots(32 * self.GB, 16 * self.GB, 16, per_agent_gb=2)[0], 3)

    def test_unknown_memory_is_conservative(self):
        self.assertEqual(self.c.slots(None, None, 16)[0], 2)

    def test_cli_runs_here(self):
        r = run([ROOT / "scripts" / "capacity.py", "--json"])
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertGreaterEqual(out["slots"], 1)
        if sys.platform in ("win32", "darwin") or sys.platform.startswith("linux"):
            self.assertIsNotNone(out["ram_total_gb"], "memory reading failed and fell back silently")
        self.assertNotEqual(run([ROOT / "scripts" / "capacity.py", "--per-agent-gb", "0"]).returncode, 0)
        self.assertEqual(out["heavy_jobs"], 1)


def git_bash():
    """A POSIX bash that understands this OS's paths (on Windows: Git Bash, not WSL)."""
    if sys.platform != "win32":
        return shutil.which("bash")
    for c in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe",):
        if c.exists():
            return str(c)
    w = shutil.which("bash")
    return w if w and "system32" not in w.lower() else None


@unittest.skipUnless(git_bash(), "needs bash")
class TestStopHookKit(unittest.TestCase):
    """templates/forge/harness/on-stop.sh: exit 2 while check.sh fails, skip unchanged turns,
    give up after 3 tries; run the way the kit's settings.json wires it."""

    HOOK = ROOT / "templates" / "forge" / "harness" / "on-stop.sh"

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="moradin_stop_"))
        (self.dir / "scripts").mkdir()
        (self.dir / ".claude" / "hooks").mkdir(parents=True)
        shutil.copy(self.HOOK, self.dir / ".claude" / "hooks" / "on-stop.sh")
        for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
            subprocess.run(["git", *args], cwd=self.dir, capture_output=True, check=True)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def check(self, code, commit=True):
        (self.dir / "scripts" / "check.sh").write_text(f"echo running\nexit {code}\n", encoding="utf-8")
        if commit:
            subprocess.run(["git", "add", "-A"], cwd=self.dir, capture_output=True)
            subprocess.run(["git", "commit", "-qm", f"check {code}", "--allow-empty"], cwd=self.dir, capture_output=True)

    def stop(self, **env):
        """Exactly the settings.json command, run by bash -c the way Claude Code runs a shell-form hook."""
        kit = json.loads((ROOT / "templates" / "forge" / "harness" / "settings.json").read_text(encoding="utf-8"))
        cmd = kit["hooks"]["Stop"][0]["hooks"][0]["command"]
        e = dict(os.environ, CLAUDE_PROJECT_DIR=self.dir.as_posix(), **env)
        return subprocess.run([git_bash(), "-c", cmd], input='{"hook_event_name": "Stop"}',
                              capture_output=True, text=True, env=e, timeout=60, cwd=self.dir)

    def test_check_that_writes_files_does_not_rerun_every_turn(self):
        (self.dir / "scripts" / "check.sh").write_text(
            "echo run >> .git/runs\ndate +%s%N > report.txt\nexit 0\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.dir, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "c"], cwd=self.dir, capture_output=True)
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual((self.dir / ".git" / "runs").read_text().count("run"), 1, "second turn changed nothing")

    def test_repo_with_no_commits_still_skips_unchanged_turns(self):
        (self.dir / "scripts" / "check.sh").write_text("echo run >> .git/runs\nexit 0\n", encoding="utf-8")
        self.stop(); self.stop()
        self.assertEqual((self.dir / ".git" / "runs").read_text().count("run"), 1)

    def test_bad_timeout_value_uses_the_default(self):
        self.check(0)
        self.assertEqual(self.stop(FORGE_CHECK_TIMEOUT="soon").returncode, 0)

    def test_input_that_never_closes_does_not_hang_the_hook(self):
        self.check(0)
        kit = json.loads((ROOT / "templates" / "forge" / "harness" / "settings.json").read_text(encoding="utf-8"))
        cmd = kit["hooks"]["Stop"][0]["hooks"][0]["command"]
        e = dict(os.environ, CLAUDE_PROJECT_DIR=self.dir.as_posix())
        p = subprocess.Popen([git_bash(), "-c", cmd], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, env=e, cwd=self.dir)
        try:
            self.assertEqual(p.wait(timeout=30), 0)   # stdin stays open the whole time
        finally:
            if p.poll() is None:
                p.kill()
            p.stdin.close()

    def test_pass_lets_claude_stop(self):
        self.check(0)
        self.assertEqual(self.stop().returncode, 0)

    def test_fail_sends_claude_back_with_the_output(self):
        self.check(1)
        r = self.stop()
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("running", r.stderr)
        self.assertIn("try 1 of 3", r.stderr)

    def test_gives_up_after_three_tries_and_warns_on_the_last(self):
        self.check(1)
        runs = [self.stop() for _ in range(3)]
        self.assertEqual([r.returncode for r in runs], [2, 2, 2])
        self.assertIn("last automatic retry", runs[2].stderr)
        r = self.stop()
        self.assertEqual(r.returncode, 0)
        self.assertIn("systemMessage", r.stdout)
        self.assertEqual(self.stop().returncode, 0, "same failing tree after giving up: chat turns don't bounce")
        (self.dir / "x.txt").write_text("change\n")
        self.assertEqual(self.stop().returncode, 2, "a change after giving up gets checked again")

    def test_a_pass_resets_the_counter(self):
        self.check(1)
        self.stop(); self.stop()
        self.check(0); self.assertEqual(self.stop().returncode, 0)
        self.check(1)
        self.assertEqual([self.stop().returncode for _ in range(3)], [2, 2, 2])

    def counted_check(self):
        """check.sh that passes only while ok.txt says good, and counts its own runs."""
        (self.dir / "scripts" / "check.sh").write_text(
            "echo run >> \"$(git rev-parse --git-dir)/runs\"\ngrep -q good ok.txt\n", encoding="utf-8")

    def runs(self):
        f = self.dir / ".git" / "runs"
        return len(f.read_text().split()) if f.exists() else 0

    def test_unchanged_tree_after_a_pass_skips_the_run(self):
        self.counted_check()
        (self.dir / "ok.txt").write_text("good\n")
        subprocess.run(["git", "add", "-A"], cwd=self.dir, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "x"], cwd=self.dir, capture_output=True)
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual(self.runs(), 1, "second stop with nothing changed must not rerun check.sh")
        (self.dir / "ok.txt").write_text("bad\n")                    # tracked edit: runs again
        self.assertEqual(self.stop().returncode, 2)

    def test_editing_an_untracked_file_reruns_the_check(self):
        self.counted_check()
        subprocess.run(["git", "add", "scripts"], cwd=self.dir, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "x"], cwd=self.dir, capture_output=True)
        (self.dir / "ok.txt").write_text("good\n")                   # untracked, like new code mid-slice
        self.assertEqual(self.stop().returncode, 0)
        (self.dir / "ok.txt").write_text("bad\n")
        self.assertEqual(self.stop().returncode, 2, "content change in an untracked file was skipped")
        (self.dir / "new").mkdir()
        (self.dir / "ok.txt").write_text("good\n"); self.stop()
        (self.dir / "new" / "f.txt").write_text("x\n")               # file inside a new untracked folder
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual(self.runs(), 4)

    def test_two_projects_in_one_repo_keep_separate_state(self):
        sub = self.dir / "b"
        (sub / "scripts").mkdir(parents=True)
        (sub / "scripts" / "check.sh").write_text("exit 1\n", encoding="utf-8")
        self.check(0)
        kit = json.loads((ROOT / "templates" / "forge" / "harness" / "settings.json").read_text(encoding="utf-8"))
        cmd = kit["hooks"]["Stop"][0]["hooks"][0]["command"].replace("$CLAUDE_PROJECT_DIR/", "%s/" % self.dir.as_posix())
        def stop_b():
            e = dict(os.environ, CLAUDE_PROJECT_DIR=sub.as_posix())
            return subprocess.run([git_bash(), "-c", cmd], input='{"hook_event_name": "Stop"}',
                                  capture_output=True, text=True, env=e, timeout=60)
        self.assertEqual(stop_b().returncode, 2)
        self.assertEqual(self.stop().returncode, 0)                   # project A passes and records its state
        self.assertEqual(stop_b().returncode, 2, "B must not inherit A's pass")

    def test_check_template_runs_only_passed_slices(self):
        shutil.copy(ROOT / "templates" / "forge" / "harness" / "check.sh", self.dir / "scripts" / "check.sh")
        t = (self.dir / "scripts" / "check.sh").read_text(encoding="utf-8")
        t = t.replace('echo "check.sh is still the template', '# echo "check.sh is still the template')
        t = t.replace('run echo "<test runner> tests/acceptance/$id"', 'run bash "tests/acceptance/$id/t.sh"')
        (self.dir / "scripts" / "check.sh").write_text(t, encoding="utf-8")
        (self.dir / ".forge").mkdir()
        (self.dir / ".forge" / "checklist.json").write_text(json.dumps({"slices": [
            {"id": "s1", "passes": True}, {"id": "s2", "passes": False},
            {"id": "s0", "passes": True, "superseded_by": "s1"}]}), encoding="utf-8")
        for sid, code in (("s1", 0), ("s2", 1), ("s0", 1)):
            (self.dir / "tests" / "acceptance" / sid).mkdir(parents=True)
            (self.dir / "tests" / "acceptance" / sid / "t.sh").write_text(f"exit {code}\n", encoding="utf-8")
        r = subprocess.run([git_bash(), "scripts/check.sh"], cwd=self.dir, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("tests/acceptance/s1", r.stdout)
        self.assertNotIn("tests/acceptance/s2", r.stdout)
        data = json.loads((self.dir / ".forge" / "checklist.json").read_text())
        data["slices"][1]["passes"] = True
        (self.dir / ".forge" / "checklist.json").write_text(json.dumps(data), encoding="utf-8")
        r = subprocess.run([git_bash(), "scripts/check.sh"], cwd=self.dir, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1, "a passed slice's failing tests must fail check.sh")

    def test_state_lives_in_the_git_dir_not_shared_tmp(self):
        self.check(1)
        self.stop()
        self.assertTrue(list((self.dir / ".git").glob("forge_check_tries_*")))

    def test_timeout_is_a_failure(self):
        (self.dir / "scripts" / "check.sh").write_text("sleep 20\n", encoding="utf-8")
        r = self.stop(FORGE_CHECK_TIMEOUT="2")
        self.assertEqual(r.returncode, 2)
        self.assertIn("timed out", r.stderr)

    def test_unfilled_template_fails(self):
        shutil.copy(ROOT / "templates" / "forge" / "harness" / "check.sh", self.dir / "scripts" / "check.sh")
        r = self.stop()
        self.assertEqual(r.returncode, 2)
        self.assertIn("still the template", r.stderr)

    def test_no_check_script_or_switched_off(self):
        self.assertEqual(self.stop().returncode, 0)
        self.check(1)
        self.assertEqual(self.stop(FORGE_STOP_CHECK="0").returncode, 0)


if __name__ == "__main__":
    unittest.main()
