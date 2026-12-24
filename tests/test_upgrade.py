import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from deploy import upgrade as u

ROOT = Path(__file__).resolve().parents[1]
UNIT = "playground.service"


class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(self.root)
        self.exe = self.root / "playpen"
        self.exe.write_text("rust")
        self.backup = self.root / "playpen.rollback"
        self.tags = {u.IMAGE: "old"}
        self.calls = []
        self.fail_command = None
        self.limited = False
        self.active = True
        self.enterContext(patch.object(subprocess, "check_output",
                                       side_effect=self.versions))
        self.health = self.enterContext(patch.object(u, "smoke_test"))
        self.server = self.enterContext(patch.object(
            u, "running_server", return_value=(UNIT, self.exe)))
        self.enterContext(patch.object(u, "run", self.command))

    def versions(self, args, **kwargs):
        self.assertEqual(args[:3], ["ponyup", "-b", "find"])
        tool, channel = args[-2:]
        versions = ["0.10.0", "0.9.2"] if channel == "release" else ["20261224"]
        return "".join(f"{tool} {channel} {v} linux\n" for v in versions)

    def command(self, *args, **kwargs):
        self.calls.append(args)
        if self.fail_command == args[:2]:
            raise RuntimeError("command failed")
        if args[:2] == ("make", "build"):
            Path("build").mkdir()
            Path("build/playpen").write_text("pony")
        if args[:2] == ("docker", "build"):
            self.assertTrue(self.active)
            self.assertIn("--pull", args)
            args[args.index("--iidfile") + 1].write_text("new")
        if args[:2] == ("docker", "tag"):
            if args[3] == u.IMAGE:
                self.assertFalse(self.active)
            self.tags[args[3]] = self.tags.get(args[2], args[2])
        if args[0] == "systemctl":
            self.assertEqual(args[2], UNIT)
            if args[1] == "stop":
                self.active = False
            if args[1] == "reset-failed":
                self.limited = False
            if args[1] == "start":
                self.assertFalse(self.limited)
                self.active = True

    def test_release(self):
        u.upgrade("release")
        self.assertIn(("ponyup", "update", "ponyc", "release", "0.10.0"), self.calls)
        for tool in ("ponyc", "corral"):
            self.assertIn(("ponyup", "select", tool, "release", "0.10.0"),
                          self.calls)
        self.assertTrue(self.active)
        self.assertEqual(self.exe.read_text(), "pony")
        self.assertEqual(self.tags[u.IMAGE], "new")
        self.assertFalse(self.backup.exists())
        self.health.assert_called_once()

    def test_image_build_failure(self):
        self.fail_command = ("docker", "build")
        with self.assertRaisesRegex(RuntimeError, "command failed"):
            u.upgrade("nightly")
        self.assertIn(("ponyup", "select", "ponyc", "nightly", "20261224"), self.calls)
        self.assertFalse(any(c[0] == "systemctl" for c in self.calls))
        self.assertEqual(self.exe.read_text(), "rust")
        self.assertEqual(self.tags, {u.IMAGE: "old"})

    def test_missing_image(self):
        self.fail_command = ("docker", "image")
        with self.assertRaisesRegex(RuntimeError, "command failed"):
            u.upgrade("release")
        self.assertFalse(any(c[0] == "systemctl" for c in self.calls))

    def test_changed_service(self):
        self.server.side_effect = [(UNIT, self.exe), ("other", self.exe)]
        with self.assertRaisesRegex(RuntimeError, "changed during"):
            u.upgrade("release")
        self.assertFalse(any(c[0] == "systemctl" for c in self.calls))

    def test_changed_after_start(self):
        live = (UNIT, self.exe)
        self.server.side_effect = [live, live, ("other", self.exe), live]
        with self.assertRaisesRegex(RuntimeError, "Unexpected server"):
            u.upgrade("release")
        self.assertEqual(self.exe.read_text(), "rust")
        self.assertEqual(self.tags[u.IMAGE], "old")

    def test_rollback(self):
        def check():
            if self.exe.read_text() == "pony":
                self.limited = True
                os.kill(os.getpid(), signal.SIGHUP)
                raise RuntimeError("bad candidate")
            self.assertEqual(self.tags[u.IMAGE], "old")

        self.health.side_effect = check
        observed = []
        def on_signal(*_):
            observed.append((self.exe.read_text(), self.tags[u.IMAGE]))

        old = signal.signal(signal.SIGHUP, on_signal)
        self.addCleanup(signal.signal, signal.SIGHUP, old)
        with self.assertRaisesRegex(RuntimeError, "bad candidate"):
            u.upgrade("nightly")
        self.assertEqual(observed, [("rust", "old")])
        self.assertTrue(self.active)
        self.assertEqual(self.exe.read_text(), "rust")
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.health.call_count, 2)

    def test_stop_fails_once(self):
        def command(*args, **kwargs):
            if args[:2] == ("systemctl", "stop"):
                u.run.side_effect = self.command
                raise RuntimeError("stop failed")
            self.command(*args, **kwargs)

        with patch.object(u, "run", side_effect=command):
            with self.assertRaisesRegex(RuntimeError, "stop failed"):
                u.upgrade("release")
        self.assertTrue(self.active)
        self.assertEqual(self.exe.read_text(), "rust")
        self.assertEqual(self.tags[u.IMAGE], "old")
        self.assertFalse(self.backup.exists())
        self.health.assert_called_once()

    def test_stop_always_fails(self):
        self.fail_command = ("systemctl", "stop")
        with self.assertRaisesRegex(RuntimeError, "Manual recovery"):
            u.upgrade("release")
        self.assertEqual(self.backup.read_text(), "rust")
        self.assertEqual(self.tags[u.PREVIOUS], "old")
        self.assertEqual(self.exe.read_text(), "rust")
        self.assertEqual(self.tags[u.IMAGE], "old")

    def test_recovery_files(self):
        self.fail_command = ("systemctl", "start")
        with self.assertRaisesRegex(RuntimeError, "Manual recovery"):
            u.upgrade("release")
        self.assertEqual(self.backup.read_text(), "rust")
        self.assertEqual(self.tags[u.PREVIOUS], "old")
        with self.assertRaisesRegex(RuntimeError, "previous failed"):
            u.upgrade("release")


class Checks(unittest.TestCase):
    def test_units(self):
        for states in (["active", "active"], ["inactive", "inactive"],
                       ["activating"]):
            with patch.object(u, "output", side_effect=states):
                with self.assertRaises(RuntimeError):
                    u.running_server()
        with patch.object(u, "output", side_effect=["inactive", "active",
                                                    str(os.getpid())]):
            with self.assertRaisesRegex(RuntimeError, "Unexpected executable"):
                u.running_server()

    def test_replaced_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "playpen"
            binary.touch()
            states = ["active", "inactive", str(os.getpid())]
            with patch.object(u, "output", side_effect=states), patch.object(
                    u, "BINARIES", (binary,)), patch.object(
                    Path, "readlink", return_value=binary):
                with self.assertRaisesRegex(RuntimeError, "Unexpected executable"):
                    u.running_server()

    def test_running_server(self):
        binary = Path("/proc/self/exe").readlink()
        for unit, states in [(UNIT, ["active", "inactive"]),
                             ("playpen.service", ["inactive", "active"])]:
            with patch.object(u, "BINARIES", (binary,)), patch.object(
                    u, "output", side_effect=states + [str(os.getpid())]):
                self.assertEqual(u.running_server(), (unit, binary))

    def test_evaluate(self):
        with patch.object(u.http.client, "HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"success":true,"stdout":"ready\\n"}'
            request = http.return_value.request
            request.side_effect = [ConnectionRefusedError, None, None, None, None]
            with patch.object(u.time, "sleep"):
                u.smoke_test()
            self.assertEqual(request.call_args.args[:2], ("POST", "/evaluate.json"))
            response.status = 500
            with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
                u.smoke_test()
            response.status = 200
            response.read.return_value = b'{"success":true,"stdout":"wrong"}'
            with self.assertRaisesRegex(RuntimeError, "evaluation failed"):
                u.smoke_test()
            response.read.return_value = b'{"success":false,"stdout":"ready\\n"}'
            with self.assertRaisesRegex(RuntimeError, "evaluation failed"):
                u.smoke_test()

    def test_refused(self):
        with patch.object(u.http.client, "HTTPConnection") as http, patch.object(
                u.time, "sleep"):
            http.return_value.request.side_effect = ConnectionRefusedError
            with self.assertRaisesRegex(RuntimeError, "did not start"):
                u.smoke_test()

    def test_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "origin"
            subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
            (repo / "deploy").mkdir()
            script = repo / "deploy/upgrade.py"
            runner = root / "systemd-run"
            runner.write_text("""#!/bin/bash
set -eu
[[ "$1 $2 $3" == "--wait --collect --unit=playground-upgrade.service" ]]
shift 5
exec "$@"
""")
            runner.chmod(0o755)
            env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}", HOME=tmp,
                       GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_COUNT="1",
                       GIT_CONFIG_KEY_0=f"url.{repo.as_uri()}.insteadOf",
                       GIT_CONFIG_VALUE_0="https://github.com/ponylang/pony-playground.git")
            for i, flags in enumerate([[], ["--nightly"]]):
                script.write_text(f'import sys\nprint({i}, sys.argv[1:])\n')
                subprocess.run(["git", "add", "."], cwd=repo, check=True)
                subprocess.run(["git", "-c", "user.name=test", "-c",
                                "user.email=t@example.org", "commit",
                                "--no-gpg-sign", "-qm", "test"], cwd=repo, check=True)
                result = subprocess.check_output(
                    ["bash", ROOT / "deploy/update-playground.bash", *flags],
                    env=env, text=True, timeout=15)
                self.assertIn(f"{i} {flags}", result)
