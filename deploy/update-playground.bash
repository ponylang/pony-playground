#!/bin/bash
set -euo pipefail

# Both release and manual updates use this unit. It survives SSH disconnects
# and systemd rejects a second start while the first update runs.
exec systemd-run --wait --collect --unit=playground-upgrade.service \
  --setenv=HOME=/root --expand-environment=no /usr/bin/python3 -I -c '
import os
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory(dir=os.environ["HOME"]) as work:
    subprocess.run(["git", "clone", "--depth=1", "--branch=main",
                    "https://github.com/ponylang/pony-playground.git", work],
                   check=True)
    subprocess.run(["git", "rev-parse", "HEAD"], cwd=work, check=True)
    subprocess.run([sys.executable, "-I", "deploy/upgrade.py", *sys.argv[1:]],
                   cwd=work, check=True)
' "$@"
