# Install the playground on Ubuntu 24.04

Install [Docker Engine](https://docs.docker.com/engine/install/ubuntu/)
and [ponyup](https://github.com/ponylang/ponyup). The account that runs
the service needs access to the Docker daemon.

## Install the build prerequisites

```bash
sudo apt-get update
sudo apt-get install build-essential libssl-dev python3 python3-pygments git ca-certificates
```

If the playground already runs on this host, go to
[Update an existing service](#update-an-existing-service).

## Build the server and sandbox for a new installation

Run these commands from the checkout at `/opt/pony-playpen`.

```bash
ponyup update ponyc nightly
ponyup update corral release
make build
docker build docker --pull -t ponylang-playpen
```

## Configure the service

Create a GitHub personal access token with the `gist` scope. Store it in
`/etc/pony-playpen.env` as a single line. Give only root read and write
access to this file.

```text
GITHUB_TOKEN=replace-with-your-token
```

For a new installation, install the service unit and start the server.
For an existing service, follow the upgrade instructions below.

```bash
sudo install -m 644 systemd/playpen.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now playpen
sudo journalctl -u playpen
```

## Update an existing service

The updater replaces the running executable in place. It keeps the service
unit, its credentials and the original executable path. Run only one of
`playground.service` and `playpen.service`. The updater accepts these paths.

* `/root/pony-playground/target/release/playpen`
* `/opt/pony-playpen/target/release/playpen`
* `/opt/pony-playpen/build/playpen`

Install the build prerequisites above and install ponyup for root at
`/root/.local/share/ponyup`. Check that the running service has a valid
`GITHUB_TOKEN`. Run the first executable named `pygmentize` on the
service's `PATH` by its full path with `-V`. A shell can skip a script
with a missing interpreter and run another copy. The server uses the
first executable it finds. Remove the old
`systemctl restart playground` entry from root's crontab. Check that
`docker image inspect ponylang-playpen` succeeds.

Install the SSH entry point from this repository. Back up any existing
`/root/update-playground.bash` first.

```bash
sudo install -m 700 deploy/update-playground.bash /root/update-playground.bash
```

The ponyc release job and the manual update job run
`bash update-playground.bash` from root's home directory. The script
starts a systemd job that continues if SSH disconnects. To see the
build and test output, run `sudo journalctl -u playground-upgrade.service`.
Wait for the job to finish before you start another update.

The job clones the head of main into a temporary directory. It runs
`deploy/upgrade.py` from that commit. This updates ponyc and Corral to
the latest releases and builds the server and sandbox before it stops
the service. For the first migration before ponyc 0.79.0, run
`sudo bash /root/update-playground.bash --nightly` to build the server
with nightly. This option applies to one run. The sandbox uses the
release compiler in both cases.

After the switch, the job checks that the server can run a Pony program.
If the check fails, the job restores the previous executable and image,
restarts the service and repeats the check. The job reports failure even
if recovery succeeds.

### Manual recovery

If rollback fails or the host loses power during the switch, inspect
the journal. Check for `playpen.rollback` beside the executable
and the old sandbox tag `ponylang-playpen:previous`. If either is missing,
stop and locate a verified backup before you proceed. A recovery
file blocks the next update. Check that the update job has stopped.
Use the unit and directory for your installation. For example, on the
original host run these commands as root.

```bash
(
  set -e
  cd /root/pony-playground/target/release
  test -x playpen.rollback
  docker image inspect ponylang-playpen:previous >/dev/null
  cp -p playpen.rollback playpen.restore
  systemctl stop playground
  mv -f playpen.restore playpen
  docker tag ponylang-playpen:previous ponylang-playpen
  systemctl reset-failed playground
  systemctl start playground
)
```

Verify the service and run a program in the browser. Once it works,
move `playpen.rollback` to a backup location before you retry the update.

## Configure the reverse proxy

If nginx already serves the playground, keep the existing site link and
TLS configuration. Set `client_max_body_size 2m;` in the active server
block. Run `sudo nginx -t && sudo systemctl reload nginx`. Skip the rest
of this section.

For a new installation, install nginx and Certbot.

```bash
sudo apt-get install nginx python3-certbot-nginx
```

Save the following configuration in
`/etc/nginx/sites-available/playground.ponylang.io.conf`. Replace the domain
with your domain. The server listens on the loopback interface.

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name playground.ponylang.io;
    client_max_body_size 2m;
    location / {
        proxy_pass http://127.0.0.1:8000;
    }
}
```

Enable the site and request a certificate for your domain.

```bash
sudo ln -s /etc/nginx/sites-available/playground.ponylang.io.conf /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d playground.ponylang.io
```
