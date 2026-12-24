import itertools
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from test_server import ROOT, request

SERVER = os.getenv("PLAYPEN", str(ROOT / "build/playpen"))

LIMIT = 8 * 1024 * 1024
DIAGNOSTIC = '\nSandbox output exceeded the 8 MiB limit (stdout and stderr combined).\n'
SIMPLE = 'actor Main\n  new create(env: Env) => env.out.print(U32(42).string())'
PACKAGES = r'''use buffered = "buffered"
use json = "json"

actor Main
  new create(env: Env) =>
    let reader = buffered.Reader
    for chunk in buffered.Writer.>u32_be(42).done().values() do
      reader.append(chunk)
    end
    env.out.print(reader.size().string())
    match json.JSONParser.parse("42")
    | let value: I64 => env.out.print(value.string())
    else env.exitcode(1)
    end
'''
PONY_TEST = r'''use pt = "pony_test"

actor \nodoc\ Main is pt.TestList
  new create(env: Env) => pt.PonyTest(env, this)
  new make() => None
  fun tag tests(test: pt.PonyTest) => test(_UserTest)

class \nodoc\ _UserTest is pt.UnitTest
  fun name(): String => "playground/user-test"
  fun apply(h: pt.TestHelper) => h.assert_eq[U32](42, 42)
'''
IMAGE_CHECK = r'''packages="$(dirname "$(dirname "$(readlink -f "$(command -v ponyc)")")")/packages"
test -d "$packages"
for file in builtin/builtin.pony pony_test/pony_test.pony \
    pony_test/_test_runner.pony pony_test/_test_record.pony \
    pony_test/_property_test.pony; do
  test -f "$packages/$file"
done
for file in buffered/_test.pony json/_test.pony json/_stream_test.pony \
    files/_non_root_test.pony net/_test_connection.pony; do
  test ! -e "$packages/$file"
done'''


class Docker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        docker = shutil.which('docker')
        if not docker or not shutil.which('pygmentize'):
            raise RuntimeError('Install Docker and Pygments before running integration tests')
        wrapper = cls.root / 'docker'
        wrapper.write_text(f'''#!/usr/bin/env python3
import os
import sys
from pathlib import Path
root = Path(__file__).parent
args = sys.argv[1:]
if args[0] == "create" and (root / "script").exists():
    assert args[-1] == "/usr/local/bin/evaluate.sh"
    args[-1:] = ["sh", "-c", (root / "script").read_text()]
if args[0] == "start":
    (root / "id").write_text(args[-1])
os.execv({docker!r}, ["docker", *args])
''')
        wrapper.chmod(0o755)
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(('127.0.0.1', 8000))
        env = dict(os.environ, PATH=f"{tmp.name}:{os.environ['PATH']}",
                   GITHUB_TOKEN='test-token')
        server = subprocess.Popen([SERVER], env=env)
        cls.addClassCleanup(server.wait, 5)
        cls.addClassCleanup(server.terminate)
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError('playpen exited')
            try:
                request('/')
                return
            except ConnectionRefusedError:
                time.sleep(.05)
        raise RuntimeError('playpen did not start')

    def submit(self, code, emit=None):
        data = {'code': code}
        path = '/evaluate.json'
        if emit:
            data['emit'] = emit
            path = '/compile.json'
        marker = self.root / 'id'
        marker.unlink(missing_ok=True)
        try:
            status, _, body = request(path, data)
            self.assertEqual(status, 200)
            self.assertTrue(marker.exists())
            return json.loads(body)
        finally:
            if marker.exists():
                cid = marker.read_text().strip()
                self.assertRegex(cid, r'^[a-f0-9]{64}$')
                check = subprocess.run(['docker', 'ps', '-aq', '--filter', 'id=' + cid],
                                       check=True, capture_output=True, timeout=10)
                if check.stdout:
                    subprocess.run(['docker', 'rm', '--force', cid],
                                   check=True, timeout=15)
                    self.fail(f'playpen left container {cid} behind')

    def test_image(self):
        subprocess.run(['docker', 'run', '--rm', 'ponylang-playpen', 'sh',
                        '-ec', IMAGE_CHECK], check=True, timeout=20)

    def test_evaluate(self):
        for source, expected in [(SIMPLE, '42\n'), (PACKAGES, '4\n42\n'),
                                 (PONY_TEST, 'playground/user-test complete')]:
            result = self.submit(source)
            self.assertTrue(result['success'], result['compiler'][:500])
            self.assertIn('Compiled with: LLVM', result['compiler'])
            self.assertEqual(result['stderr'], '')
            if source == PONY_TEST:
                self.assertIn(expected, result['stdout'])
                self.assertIn('1 test ran.', result['stdout'])
            else:
                self.assertEqual(result['stdout'], expected)

    def test_compile(self):
        for source in [SIMPLE, PACKAGES]:
            for emit, markers in [('llvm-ir', ['source_filename']),
                                  ('asm', ['Main_tag_create_ioo', 'Main$tag_create_ioo'])]:
                result = self.submit(source, emit)
                self.assertEqual(list(result), ['result'])
                self.assertTrue(any(marker in result['result'] for marker in markers))
        result = self.submit('actor Maine\n  new create(env: Env) => None', 'asm')
        self.assertEqual(list(result), ['error'])
        self.assertIn("no Main actor found in module 'main'", result['error'])

    def stream(self, script, overflow, ok):
        path = self.root / 'script'
        path.write_text(script)
        try:
            result = self.submit('')
        finally:
            path.unlink()
        self.assertEqual(result['success'], ok)
        self.assertEqual(result['stderr'].endswith(DIAGNOSTIC), overflow)
        return result['compiler'], result['stderr'].removesuffix(DIAGNOSTIC)

    def test_limits(self):
        for redirect, exit_code, size in itertools.product(
                ['', '>&2'], [0, 1], [0, LIMIT-1, LIMIT, LIMIT+1, LIMIT*16]):
            with self.subTest(redirect=redirect, exit_code=exit_code, size=size):
                out, err = self.stream(f'head -c {size} /dev/zero {redirect}; exit {exit_code}',
                                       size > LIMIT, (size <= LIMIT) and not exit_code)
                data, empty = (err, out) if redirect else (out, err)
                self.assertEqual(len(empty), 0)
                self.assertEqual(data.count('\0'), min(size, LIMIT))
                self.assertEqual(len(data), min(size, LIMIT))

    def test_mixed(self):
        for extra in (0, 1):
            half = LIMIT // 2
            out, err = self.stream(f'head -c {half} /dev/zero; head -c {half+extra} /dev/zero >&2',
                                   bool(extra), not extra)
            self.assertEqual(len(out) + len(err), LIMIT)
            self.assertEqual(out.count('\0') + err.count('\0'), LIMIT)
        for script in ['yes x', 'yes x >&2', 'yes x & yes x >&2; wait']:
            out, err = self.stream(script, True, False)
            self.assertEqual(len(out) + len(err), LIMIT)

    def test_timeout(self):
        self.assertEqual(self.stream('printf out; printf err >&2; sleep 35',
                                     False, False), ('out', 'err'))


if __name__ == '__main__':
    unittest.main()
