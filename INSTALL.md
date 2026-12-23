# Install the playground on Ubuntu 24.04

Install [Docker Engine](https://docs.docker.com/engine/install/ubuntu/)
and [ponyup](https://github.com/ponylang/ponyup). The account that runs
the service needs access to the Docker daemon.

## Build the server and sandbox

Run these commands from the checkout at `/opt/pony-playpen`.

```bash
sudo apt-get update
sudo apt-get install build-essential libssl-dev python3 python3-pygments git ca-certificates
ponyup update ponyc nightly 20261223
ponyup update corral release
corral fetch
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

If you upgrade from Rust, use `systemctl status playground playpen` to
identify the old service. If you used `playground.service`, remove the
`systemctl restart playground` entry from root's crontab. Then run
`sudo systemctl disable --now playground.service` to free port 8000.
If you already use `playpen.service`, the following commands replace its
unit and restart it.

Install the service unit and start the server.

```bash
sudo install -m 644 systemd/playpen.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable playpen
sudo systemctl restart playpen
sudo readlink -f "/proc/$(systemctl show -p MainPID --value playpen)/exe"
sudo journalctl -u playpen
```

Verify that `readlink` shows `/opt/pony-playpen/build/playpen`. Update any
external deployment script to run `corral fetch` and `make build`.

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
