from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import ssl
import subprocess
import threading


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_gist(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append((self.command, self.path,
                                  self.headers.get('Authorization'), body))
        status = 201 if self.command == 'POST' else 200
        if self.server.fail == self.command:
            status = 500
        url = 'https://gist.github.com/abc'
        response = dict(id='abc', node_id='node', public=True, files={},
                        comments=0, truncated=False, created_at='', updated_at='',
                        url=url, html_url=url + '/' + self.command,
                        forks_url=url, commits_url=url, comments_url=url,
                        git_pull_url=url, git_push_url=url,
                        description=body.get('description'))
        data = json.dumps(response).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_PATCH = handle_gist


def make_certificate(root):
    key = root / 'key.pem'
    cert = root / 'cert.pem'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048',
                    '-nodes', '-days', '1', '-subj', '/CN=localhost',
                    '-addext', 'subjectAltName=DNS:localhost',
                    '-keyout', key, '-out', cert], check=True,
                   capture_output=True, timeout=10)
    return cert, key


def start_github(case, root):
    cert, key = make_certificate(root)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    server = ThreadingHTTPServer(('127.0.0.1', 18443), Handler)
    case.addClassCleanup(server.server_close)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.calls = []
    server.fail = None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    case.addClassCleanup(server.shutdown)
    return server
