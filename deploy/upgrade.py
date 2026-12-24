import argparse
import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time

IMAGE = "ponylang-playpen"
PREVIOUS = IMAGE + ":previous"
BINARIES = (
    Path("/root/pony-playground/target/release/playpen"),
    Path("/opt/pony-playpen/target/release/playpen"),
    Path("/opt/pony-playpen/build/playpen"),
)


def run(*args, timeout=120):
    subprocess.run(args, check=True, timeout=timeout)


def output(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def install(tool, channel):
    # An update can leave a different version selected on a cache hit.
    listing = subprocess.check_output(
        ["ponyup", "-b", "find", tool, channel], text=True, timeout=120)
    versions = [row[2] for row in map(str.split, listing.splitlines())
                if len(row) == 4 and row[:2] == [tool, channel]]
    version = max(versions, key=lambda v: tuple(map(int, v.split("."))))
    run("ponyup", "update", tool, channel, version, timeout=600)
    run("ponyup", "select", tool, channel, version)


def running_server():
    active = []
    for unit in ("playground.service", "playpen.service"):
        state = output("systemctl", "show", "-p", "ActiveState", "--value", unit)
        if state == "active":
            active.append(unit)
        elif state != "inactive":
            raise RuntimeError(f"Unexpected state for {unit}: {state}")
    if len(active) != 1:
        raise RuntimeError("Expected one active playground service")
    unit = active[0]
    pid = int(output("systemctl", "show", "-p", "MainPID", "--value", unit))
    exe = Path(f"/proc/{pid}/exe")
    binary = exe.readlink()
    if binary not in BINARIES or not binary.samefile(exe):
        raise RuntimeError(f"Unexpected executable for {unit}: {binary}")
    return unit, binary


def smoke_test():
    code = 'actor Main\n  new create(env: Env) => env.out.print("ready")'
    for _ in range(40):
        conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=35)
        try:
            conn.request("POST", "/evaluate.json", json.dumps({"code": code}),
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"Evaluation returned HTTP {response.status}")
            result = json.load(response)
            if result["success"] is not True or result["stdout"] != "ready\n":
                raise RuntimeError("Playground evaluation failed")
            return
        except ConnectionRefusedError:
            time.sleep(.25)
        finally:
            conn.close()
    raise RuntimeError("Playground did not start")


def start(unit, binary):
    run("systemctl", "start", unit)
    smoke_test()
    if running_server() != (unit, binary):
        raise RuntimeError("Unexpected server after restart")


def activate(unit, binary, candidate, image):
    backup = binary.with_name("playpen.rollback")
    run("docker", "tag", IMAGE, PREVIOUS)
    # Keep termination signals blocked through activation and rollback.
    mask = signal.pthread_sigmask(signal.SIG_BLOCK,
                                  {signal.SIGHUP, signal.SIGINT, signal.SIGTERM})
    try:
        os.link(binary, backup)
        try:
            run("systemctl", "stop", unit)
            candidate.replace(binary)
            run("docker", "tag", image, IMAGE)
            start(unit, binary)
        except Exception:
            try:
                run("systemctl", "stop", unit)
                candidate.unlink(missing_ok=True)
                os.link(backup, candidate)
                candidate.replace(binary)
                run("docker", "tag", PREVIOUS, IMAGE)
                run("systemctl", "reset-failed", unit)
                start(unit, binary)
            except Exception:
                raise RuntimeError(
                    f"Manual recovery required with {backup} and {PREVIOUS}")
            backup.unlink()
            raise
        backup.unlink()
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def upgrade(channel):
    unit, binary = running_server()
    if binary.with_name("playpen.rollback").exists():
        raise RuntimeError("Resolve the previous failed upgrade first")
    run("pygmentize", "-V")
    install("ponyc", channel)
    install("corral", "release")
    run("ponyc", "--version")
    run("make", "build", timeout=900)
    with tempfile.TemporaryDirectory(dir=binary.parent) as stage:
        iid = Path(stage) / "image"
        run("docker", "build", "--pull", "--iidfile", iid, "docker", timeout=900)
        image = iid.read_text().strip()
        run("docker", "image", "inspect", "--format", "{{.Id}}", image)
        candidate = Path(stage) / "playpen"
        shutil.copy2("build/playpen", candidate)
        if running_server() != (unit, binary):
            raise RuntimeError("The running server changed during the build")
        activate(unit, binary, candidate, image)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nightly", action="store_true")
    args = parser.parse_args()
    os.environ["PATH"] = f"{Path.home()}/.local/share/ponyup/bin:" + os.environ["PATH"]
    upgrade("nightly" if args.nightly else "release")
