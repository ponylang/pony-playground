Pony Playground
---------------

Run these commands as root. Use playground.service on the original host
and playpen.service on a new installation. See INSTALL.md for setup and
recovery.

Restart the original service
# systemctl restart playground.service

Build and deploy main with the current release
# bash /root/update-playground.bash

Show logs
# journalctl -ru playground-upgrade.service
# journalctl -ru playground.service
