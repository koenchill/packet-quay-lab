#!/usr/bin/env bash
set -euo pipefail
role=$1
cd "$(dirname "$0")/.."
install -d -m 0755 /opt/packetquay
cp -a app /opt/packetquay/
dnf install -y bind-utils
case "$role" in
  console)
    dnf install -y nginx openssl
    bash scripts/tls.sh /etc/packetquay/tls
    nginx -t -c /opt/packetquay/app/console/nginx.conf
    cat > /etc/systemd/system/packetquay-console.service <<'EOF'
[Unit]
Description=Quay Console
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0
[Service]
ExecStart=/usr/sbin/nginx -c /opt/packetquay/app/console/nginx.conf -g 'daemon off;'
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
    systemctl enable packetquay-console
    systemctl restart packetquay-console
    ;;
  relay)
    dnf install -y python3-pip
    id packetquay >/dev/null 2>&1 || useradd --system --no-create-home --shell /sbin/nologin packetquay
    install -d -m 0700 /etc/packetquay
    python3 -m venv /opt/packetquay/venv
    /opt/packetquay/venv/bin/pip install --disable-pip-version-check -r app/relay/requirements.txt
    export PQ_DB_HOST=$2 PQ_ADMIN_SECRET=$3 PQ_APP_SECRET=$4
    export PQ_DB_CA=/opt/packetquay/rds-ca.pem
    curl -fsS --retry 3 https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -o "$PQ_DB_CA"
    chmod 0644 "$PQ_DB_CA"
    umask 077
    /opt/packetquay/venv/bin/python app/relay/init_db.py
    chmod 0600 /etc/packetquay/relay.env
    umask 022
    cat > /etc/systemd/system/packetquay-relay.service <<'EOF'
[Unit]
Description=Signal Relay
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0
[Service]
User=packetquay
EnvironmentFile=/etc/packetquay/relay.env
ExecStartPre=/opt/packetquay/venv/bin/python /opt/packetquay/app/relay/relay.py --init-only
ExecStart=/opt/packetquay/venv/bin/python /opt/packetquay/app/relay/relay.py --bind 10.42.10.20
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=true
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
    # ProtectHome=true makes /home unreadable, and libpq treats an unreadable
    # ~/.postgresql/postgresql.crt as a fatal error instead of a missing optional file.
    systemctl daemon-reload
    systemctl enable packetquay-relay
    systemctl restart packetquay-relay
    ;;
  beacon) ;;
  *) echo "Unknown node role: $role" >&2; exit 2 ;;
esac
