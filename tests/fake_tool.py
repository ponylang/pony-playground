#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
import time

root = Path(sys.argv[0]).parent
tool = Path(sys.argv[0]).name
args = sys.argv[1:]
with (root / 'calls').open('a') as log:
    print(json.dumps([tool, *args, 'GITHUB_TOKEN' in os.environ]), file=log)
if tool == 'pygmentize':
    if args == ['-V']:
        sys.exit(int((root / 'broken').exists()))
    content = sys.stdin.buffer.read()
    if content == b'highlight failure':
        sys.exit(2)
    sys.stdout.buffer.write(args[1].encode() + b':' + content)
elif args[0] == 'create':
    if os.environ.get('DOCKER_CONTEXT') != 'test-context':
        sys.exit(2)
    if (root / 'fail-create').exists():
        sys.exit(1)
    print(os.urandom(32).hex())
elif args[0] == 'start':
    code = sys.stdin.buffer.read()
    if code.startswith(b'limit '):
        size = int(code.split()[1])
        sys.stdout.buffer.write(b'x' * (size // 2))
        sys.stdout.buffer.flush()
        sys.stderr.buffer.write(b'y' * (size - (size // 2)))
    elif code in [b'delayed', b'bad-stop']:
        sys.stdout.buffer.write(b'x' * (8 * 1024 * 1024 + 1))
        sys.stdout.buffer.flush()
        for _ in range(400):
            if (root / (args[-1] + '-removed')).exists():
                (root / 'drained').touch()
                break
            time.sleep(.02)
    elif code in [b'timeout', b'timeout-limit']:
        sys.stdout.buffer.write(b'compiler\xffbefore')
        sys.stdout.buffer.flush()
        for _ in range(1500):
            if (root / args[-1]).exists():
                break
            time.sleep(.02)
        else:
            sys.exit(1)
        sys.stderr.buffer.write(b'after')
        if code == b'timeout-limit':
            sys.stderr.buffer.write(b'y' * (8 * 1024 * 1024))
    elif code == b'first':
        (root / 'first').touch()
        for _ in range(300):
            if (root / 'second').exists():
                break
            time.sleep(.02)
        else:
            sys.exit(1)
        sys.stdout.buffer.write(b'first')
    elif code == b"wait":
        (root / "waiting").touch()
        for _ in range(300):
            if (root / "release").exists():
                break
            time.sleep(.02)
    elif code == b'invalid':
        sys.stderr.buffer.write(b'compile error')
        sys.exit(1)
    elif code == b"utf8":
        sys.stdout.buffer.write(b"compiler\xffa\xed\xa0\x80b\xc0\x80c\xe2\x82")
    elif code.startswith(b'hex:'):
        sys.stdout.buffer.write(b'compiler\xff' + bytes.fromhex(code[4:].decode()))
    elif code == b'bytes':
        sys.stdout.buffer.write(b'abc\xff\x00\xff')
    else:
        sys.stdout.buffer.write(b'compiler\xff' + code)
elif args[0] == 'stop':
    (root / args[-1]).touch()

    if (root / 'bad-stop').exists():
        sys.exit(1)
elif args[0] == 'rm':
    (root / (args[-1] + '-removed')).touch()
    if (root / 'bad-rm').exists():
        sys.exit(1)
