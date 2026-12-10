#!/usr/bin/with-contenv bashio
set -euo pipefail

bashio::log.info "Rendering Phone Guard configuration..."

mkdir -p /data/phone_guard /var/log/asterisk /var/run/asterisk /var/spool/asterisk

# Supervisor/bind mounts may provide /data with mode 0700. Allow only
# directory traversal by Asterisk; keep the original SIP secrets root-only.
chown root:root /data/options.json
chmod 0600 /data/options.json
chgrp asterisk /data
chmod g+x /data

python3 /opt/phone_guard/render_config.py /data/options.json

# The AGI process runs with the Asterisk user and needs read/write access only
# to Phone Guard's runtime/log directory, not to the raw provider credentials.
# Asterisk also needs to create its SQLite AstDB in astdbdir.
chown asterisk:asterisk /var/lib/asterisk
chown -R asterisk:asterisk \
  /data/phone_guard \
  /var/log/asterisk \
  /var/run/asterisk \
  /var/spool/asterisk

chmod 0750 /data/phone_guard
chown root:asterisk /data/phone_guard/runtime.json
chmod 0640 /data/phone_guard/runtime.json

chown root:asterisk /etc/asterisk/pjsip.conf /etc/asterisk/extensions.conf /etc/asterisk/rtp.conf
chmod 0640 /etc/asterisk/pjsip.conf /etc/asterisk/extensions.conf /etc/asterisk/rtp.conf

bashio::log.info "Starting Asterisk..."
exec asterisk -f -U asterisk -G asterisk -vvv
