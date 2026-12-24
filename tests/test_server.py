import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from github_stub import make_certificate, start_github

ROOT = Path(__file__).resolve().parents[1]
SERVER = os.getenv('PLAYPEN', str(ROOT / 'build/test/playpen'))


def request(path, data=None, method=None, mime='application/json'):
    connection = http.client.HTTPConnection('127.0.0.1', 8000, timeout=35)
    try:
        body = json.dumps(data) if isinstance(data, dict) else data
        connection.request(method or ('GET' if data is None else 'POST'),
                           path, body, {'Content-Type': mime})
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        for tool in ('docker', 'pygmentize'):
            dest = cls.root / tool
            shutil.copyfile(ROOT / 'tests/fake_tool.py', dest)
            dest.chmod(0o755)
        cls.env = dict(os.environ, PATH=f"{tmp.name}:/usr/bin:/bin",
                       GITHUB_TOKEN='test-token', DOCKER_CONTEXT='test-context')
        cls.github = start_github(cls, cls.root)
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(('127.0.0.1', 8000))
        process = subprocess.Popen([SERVER], cwd=tmp.name, env=cls.env)
        cls.addClassCleanup(process.wait, 5)
        cls.addClassCleanup(process.terminate)
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError('server exited during startup')
            try:
                request('/')
                return
            except ConnectionRefusedError:
                time.sleep(.05)
        raise RuntimeError('server did not start')

    def setUp(self):
        self.log = self.root / 'calls'
        self.log.write_text('')

    def calls(self):
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        for call in calls:
            self.assertFalse(call.pop(), 'token leaked to child')
        return calls

    def test_static(self):
        for name, mime in [('web.html', 'text/html'), ('web.css', 'text/css'),
                           ('web.js', 'application/javascript'),
                           ('mode-pony.js', 'application/javascript')]:
            path = '/' if name == 'web.html' else '/static/' + name
            status, headers, body = request(path)
            self.assertEqual(status, 200)
            self.assertEqual(headers['Content-Type'], mime)
            self.assertIsNone(headers['Access-Control-Allow-Origin'])
            self.assertEqual(body, (ROOT / 'static' / name).read_bytes())
            head_status, head_headers, head_body = request(path, method='HEAD')
            self.assertEqual(head_status, 200)
            self.assertEqual(head_headers['Content-Type'], mime)
            self.assertEqual(int(head_headers['Content-Length']), len(body))
            self.assertEqual(head_body, b'')
            if name == 'web.js':
                deadline, = re.findall(rb'AbortSignal.timeout\((\d+)\)', body)
                self.assertGreaterEqual(int(deadline), 30_000)
        self.assertEqual(request('/static/unknown')[0], 404)

    def test_evaluate(self):
        status, headers, body = request('/evaluate.json', dict(code='42', extra=True))
        self.assertEqual(status, 200)
        self.assertEqual(headers['Access-Control-Allow-Origin'],
                         'https://tutorial.ponylang.io')
        self.assertEqual(json.loads(body), dict(success=True, compiler='compiler',
                                               stdout='42', stderr=''))
        create, start, remove = self.calls()
        self.assertEqual(create, ['docker', 'create', '--cap-drop=ALL',
                                  '--memory=1024m', '--net=none', '--pids-limit=20',
                                  '--security-opt=no-new-privileges', '--interactive',
                                  'ponylang-playpen:latest', '/usr/local/bin/evaluate.sh'])
        self.assertEqual(start[:-1], ['docker', 'start', '--attach', '--interactive'])
        self.assertEqual(remove, ['docker', 'rm', '--force', start[-1]])

    def test_compile(self):
        for emit, flag, lexer in [('asm', 'asm', 'gas'), ('llvm-ir', 'ir', 'llvm')]:
            status, headers, body = request('/compile.json',
                dict(code='42', emit=emit, branch='regions'))
            self.assertEqual(status, 200)
            self.assertIsNone(headers['Access-Control-Allow-Origin'])
            self.assertEqual(json.loads(body), {'result': lexer + ':42'})
            self.assertEqual(self.calls()[-4][-3:], ['plietar/ponylang-playpen:regions',
                             '/usr/local/bin/compile.sh', '--pass=' + flag])
        self.assertEqual(json.loads(request('/compile.json',
            dict(code='invalid', emit='asm'))[2]), {'error': 'compile error'})
        self.assertEqual(request('/compile.json',
            dict(code='highlight failure', emit='asm'))[0], 500)

    def test_validation(self):
        for path, data, status in [
            ('evaluate', b'{', 400), ('evaluate', b'{"code":""}{', 400), ('evaluate', {}, 422),
            ('evaluate', dict(code='', branch='bogus'), 422),
            ('compile', dict(code='', emit='bad'), 422),
            ('gist', dict(code='', branch='', base_url='relative'), 422)]:
            self.assertEqual(request('/' + path + '.json', data)[0], status)
        self.assertEqual(request('/evaluate.json', {}, mime='text/plain')[0], 415)
        self.assertEqual(self.calls(), [])
        self.assertEqual(request('/evaluate.json', dict(code='', branch=None))[0], 200)

    def test_bytes(self):
        body = json.loads(request('/evaluate.json', dict(code='bytes'))[2])
        self.assertEqual(body['compiler'], 'abc')
        self.assertEqual(body['stdout'], '\0\ufffd')

    def test_output_limit(self):
        limit = 8 * 1024 * 1024
        message = '\nSandbox output exceeded the 8 MiB limit (stdout and stderr combined).\n'
        for size in [limit - 1, limit, limit + 1]:
            body = json.loads(request('/evaluate.json', dict(code=f'limit {size}'))[2])
            self.assertEqual(body['success'], size <= limit)
            self.assertEqual(body['stderr'].endswith(message), size > limit)
            self.assertEqual(len(body['compiler']) + len(body['stderr'].removesuffix(message)),
                             min(limit, size))

        error = json.loads(request('/compile.json',
            dict(code=f'limit {limit + 1}', emit='asm'))[2])
        self.assertEqual(list(error), ['error'])
        self.assertTrue(error['error'].endswith(message))
        self.assertFalse(any(call[0] == 'pygmentize' for call in self.calls()))

    def test_timeout(self):
        start_time = time.monotonic()
        body = json.loads(request('/evaluate.json', dict(code='timeout'))[2])
        self.assertGreaterEqual(time.monotonic() - start_time, 19.9)
        self.assertEqual(body, dict(success=False, compiler='compiler',
                                    stdout='before', stderr='after'))
        create, start, stop, remove = self.calls()
        self.assertEqual(stop, ['docker', 'stop', '-t', '0', start[-1]])
        self.assertEqual(remove, ['docker', 'rm', '--force', start[-1]])

    def test_create_failure(self):
        marker = self.root / 'fail-create'
        marker.touch()
        self.addCleanup(marker.unlink)
        self.assertEqual(request('/evaluate.json', dict(code='42'))[0], 500)
        self.assertEqual(len(self.calls()), 1)

    def test_gist(self):
        for branch in ['release', 'a&b']:
            payload = dict(code='42', base_url='https://example.org/?a=b#test',
                           branch=branch)
            self.github.calls.clear()
            self.github.fail = None
            status, headers, data = request('/gist.json', payload)
            self.assertEqual(status, 200, self.github.calls)
            self.assertIsNone(headers['Access-Control-Allow-Origin'])
            url = 'https://example.org/?a=b&gist=abc'
            if branch != 'release':
                url += '&branch=a%26b'
            url += '#test'
            self.assertEqual(json.loads(data), dict(gist_id='abc', play_url=url,
                             gist_url='https://gist.github.com/abc/PATCH'))
            post, patch = self.github.calls
            self.assertEqual(post[:3], ('POST', '/gists', 'Bearer test-token'))
            self.assertEqual(patch[:3], ('PATCH', '/gists/abc', 'Bearer test-token'))
            self.assertTrue(post[3]['public'])
            self.assertEqual(post[3]['files'], {'main.pony': {'content': '42'}})
            self.assertEqual(patch[3].get('files', {}), {})
            self.assertEqual(patch[3]['description'],
                             f'Shared via Pony Playground ({url})')
        payload.update(branch='release', base_url='https://playground.ponylang.io')
        response = json.loads(request('/gist.json', payload)[2])
        self.assertEqual(response['play_url'], 'https://playground.ponylang.io/?gist=abc')
        for operation in ['POST', 'PATCH']:
            self.github.calls.clear()
            self.github.fail = operation
            self.assertEqual(request('/gist.json', payload)[0], 500)
            self.assertEqual(self.github.calls[-1][0], operation)

    def test_body_limit(self):
        source = b'x' * ((2 * 1024 * 1024) - len(b'{"code":""}'))
        data = b'{"code":"' + source + b'"}'
        status, _, result = request('/evaluate.json', data)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(result)['stdout'].encode() == source)
        self.log.write_text('')
        self.assertEqual(request('/evaluate.json', data + b' ')[0], 413)
        self.assertEqual(self.calls(), [])

    def test_startup(self):
        with tempfile.TemporaryDirectory() as missing:
            result = subprocess.run([SERVER], cwd=missing, env=self.env, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Cannot load the test certificate", result.stderr)
        env = self.env.copy()
        del env['GITHUB_TOKEN']
        result = subprocess.run([SERVER], cwd=self.root, env=env, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'GITHUB_TOKEN', result.stderr)
        marker = self.root / 'broken'
        marker.touch()
        self.addCleanup(marker.unlink)
        result = subprocess.run([SERVER], cwd=self.root, env=self.env, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'pygmentize', result.stderr)
        self.assertEqual(self.calls(), [['pygmentize', '-V']])

    def test_concurrent_requests(self):
        from concurrent.futures import ThreadPoolExecutor

        def evaluate(i):
            return json.loads(request('/evaluate.json', dict(code=str(i)))[2])['stdout']

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(evaluate, range(4))), list(map(str, range(4))))
        starts = [c[-1] for c in self.calls() if c[1] == 'start']
        removes = [c[-1] for c in self.calls() if c[1] == 'rm']
        self.assertEqual(len(set(starts)), 4)
        self.assertCountEqual(starts, removes)

    def test_disconnect(self):
        data = json.dumps(dict(code='wait')).encode()
        with socket.create_connection(('127.0.0.1', 8000), 3) as client:
            client.sendall(b'POST /evaluate.json HTTP/1.1\r\nHost: localhost\r\n'
                           b'Content-Type: application/json\r\nContent-Length: '
                           + str(len(data)).encode() + b'\r\n\r\n' + data)
            for _ in range(200):
                if (self.root / 'waiting').exists():
                    break
                time.sleep(.02)
            else:
                self.fail('sandbox did not start')
        (self.root / 'release').touch()
        for _ in range(200):
            if any(c[1] == 'rm' for c in self.calls()):
                break
            time.sleep(.02)
        create, start, remove = self.calls()
        self.assertEqual(remove, ['docker', 'rm', '--force', start[-1]])
        self.assertEqual(request('/evaluate.json', dict(code='42'))[0], 200)

    def test_reject_ambiguous_input(self):
        self.github.calls.clear()
        for raw in [b'{"code":"one","code":"two"}',
                    b'{"code":"","branch":null,"branch":"regions"}']:
            self.assertEqual(request('/evaluate.json', raw)[0], 422)
        for raw in [b'{"code":"\xff"}', b'{"code":"\xe2\x82"}']:
            self.assertEqual(request('/evaluate.json', raw)[0], 400)
        for url in ['http:', 'https:///path', 'https://bad host/',
                    'https://bad|host/', 'https://bad%20host/']:
            self.assertEqual(request('/gist.json',
                dict(code='42', branch='release', base_url=url))[0], 422)
        self.assertEqual(self.github.calls, [])
        self.assertEqual(self.calls(), [])

    def test_utf8(self):
        data = json.loads(request('/evaluate.json', dict(code='utf8'))[2])
        self.assertEqual(data['stdout'], 'a\ufffd\ufffd\ufffdb\ufffd\ufffdc\ufffd')

    def test_allow(self):
        for path, method, allow in [('/', 'POST', 'GET,HEAD'),
                                    ('/evaluate.json', 'GET', 'POST')]:
            status, headers, _ = request(path, method=method)
            self.assertEqual(status, 405)
            self.assertEqual(headers.get('Allow', '').replace(' ', ''), allow)

    def test_force_remove(self):
        for case, expected in [('delayed', 200), ('bad-stop', 500), ('bad-rm', 500)]:
            with self.subTest(case=case):
                self.log.write_text('')
                marker = self.root / case
                marker.touch()
                try:
                    status, _, _ = request('/evaluate.json', dict(code=case))
                finally:
                    marker.unlink()
                self.assertEqual(status, expected)
                self.assertEqual(sum(c[1] == 'rm' for c in self.calls()), 1)
                if case != 'bad-rm':
                    self.assertTrue((self.root / 'drained').exists())
                    (self.root / 'drained').unlink()

    def test_overflow_during_drain(self):
        data = json.loads(request('/evaluate.json', dict(code='timeout-limit'))[2])
        self.assertFalse(data['success'])
        self.assertEqual(data['stdout'], 'before')
        diagnostic = '\nSandbox output exceeded the 8 MiB limit (stdout and stderr combined).\n'
        self.assertTrue(data['stderr'].endswith(diagnostic))
        self.assertTrue(data['stderr'].startswith('after'))
        self.assertEqual([c[1] for c in self.calls()], ['create', 'start', 'stop', 'rm'])
        self.assertEqual(len(data['stderr']) - len(diagnostic) + len(b'compiler\xffbefore'),
                         8 * 1024 * 1024)

    def test_pipeline(self):
        def post(code):
            data = json.dumps(dict(code=code)).encode()
            return (b'POST /evaluate.json HTTP/1.1\r\nHost: localhost\r\n'
                    b'Content-Type: application/json\r\nContent-Length: '
                    + str(len(data)).encode() + b'\r\n\r\n' + data)

        with socket.create_connection(('127.0.0.1', 8000), 5) as client:
            client.sendall(post('first') + post('second'))
            for _ in range(200):
                if (self.root / 'first').exists() and any(
                        c[1] == 'rm' for c in self.calls()):
                    break
                time.sleep(.02)
            else:
                self.fail('second request did not finish before the first')
            (self.root / 'second').touch()
            with client.makefile('rb') as stream:
                for key, value in [('compiler', 'first'), ('stdout', 'second')]:
                    self.assertIn(b' 200 ', stream.readline())
                    headers = http.client.parse_headers(stream)
                    body = json.loads(stream.read(int(headers['Content-Length'])))
                    self.assertEqual(body[key], value)

    def test_four_byte_utf8(self):
        for raw in [b'\xf0\x90\x80\x80', b'\xf4\x8f\xbf\xbf', b'\xf4\x90\x80\x80',
                    b'\xf0\x90\x80', b'\xf1\x80z', b'\xf0\x80\x80\x80', b'\xef\xbf\xbd']:
            data = json.loads(request('/evaluate.json', dict(code='hex:' + raw.hex()))[2])
            self.assertEqual(data['stdout'], raw.decode('utf-8', 'replace'))

    def test_browser_defaults(self):
        status, headers, _ = request('/evaluate.json', method='OPTIONS')
        self.assertEqual(status, 200)
        self.assertEqual(headers['Access-Control-Allow-Origin'],
                         'https://tutorial.ponylang.io')
        for path in ['/evaluate.json', '/compile.json']:
            self.log.write_text('')
            data = dict(code='42', branch='release', emit='asm', extra=[dict(code=False)])
            self.assertEqual(request(path, data)[0], 200)
            self.assertIn('ponylang-playpen:latest', self.calls()[0])

    def test_json_media_types(self):
        for mime in ['application/json ; charset=utf-8', 'application/problem+json']:
            self.assertEqual(request('/evaluate.json', dict(code='42'), mime=mime)[0], 200)
        self.assertEqual(request('/evaluate.json', dict(code='42'),
                                 mime='application/a/b+json')[0], 415)

    def test_untrusted_certificate(self):
        self.github.calls.clear()
        self.github.fail = None
        context = self.github.socket.context
        with tempfile.TemporaryDirectory() as other:
            cert, key = make_certificate(Path(other))
            context.load_cert_chain(cert, key)
            try:
                status, _, _ = request('/gist.json', dict(code='42', branch='release',
                    base_url='https://playground.ponylang.io'))
                self.assertEqual(status, 500)
                self.assertEqual(self.github.calls, [])
            finally:
                context.load_cert_chain(self.root / 'cert.pem', self.root / 'key.pem')
