Pony Playground
---------------

Useful commands, these require sudo first:

Restarting the playground
# systemctl restart playpen.service

Before the first update from Rust, follow INSTALL.md to configure the token
and install the new service unit. Run systemctl daemon-reload before restart.

Updating the playground
# cd /opt/pony-playpen
# git pull
# corral fetch
# make build
# systemctl restart playpen.service

Showing logs
# journalctl -ru playpen.service


---------------
