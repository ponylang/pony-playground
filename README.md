# Pony Playground

The playground runs Pony programs in Docker containers. It can also show
assembly and LLVM IR or share a program as a public GitHub Gist.

The server gives each sandbox 20 seconds and 8 MiB of combined stdout and
stderr. Compiler diagnostics count toward the limit. If the sandbox exceeds
the 8 MiB output limit, the server stops it and returns an output-limit error.

The original playground used the [Rust playpen](https://github.com/rust-lang/rust-playpen)
as a starting point.

## Run locally

Install Docker, Python 3, Pygments, Make, OpenSSL 3 development files and
[ponyup](https://github.com/ponylang/ponyup). Run these commands on Linux.

```bash
ponyup update ponyc nightly
ponyup update corral release
make build
docker build docker -t ponylang-playpen
GITHUB_TOKEN=local-test build/playpen
```

Open [the local playground](http://127.0.0.1:8000). The placeholder token
lets you compile and run code. To share code, set `GITHUB_TOKEN` to a GitHub
personal access token with the `gist` scope.

See [the installation guide](INSTALL.md) to run the server as a service.

## Test

Stop the local server first. The tests use loopback ports 8000 and 18443.

* Run `make lint` to check the Pony source with `pony-lint`.
* Run `make test` with Python 3.11 or later, Git, Bash, Node.js and the OpenSSL CLI. The test build
  uses a local HTTPS server for Gists and test programs for Docker and Pygments.
  The upgrade tests use a local Git repository and simulate service changes.
* Run `make integration` after you build the sandbox image. This runs the
  production server with Docker and Pygments.
