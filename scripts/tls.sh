#!/usr/bin/env bash
set -euo pipefail
install -d -m 0700 "$1"
cd "$1"
if [[ ! -s server.pem || ! -s server.key || ! -s ca.pem ]] ||
   ! openssl x509 -in server.pem -noout -checkend 86400 >/dev/null; then
  umask 077
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  openssl req -x509 -newkey rsa:2048 -nodes -days 365 -sha256 \
    -subj '/CN=PacketQuay Lab CA' -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' -keyout "$tmp/ca.key" -out "$tmp/ca.pem"
  openssl req -new -newkey rsa:2048 -nodes \
    -subj '/CN=console.packetquay.example.test' -keyout "$tmp/server.key" -out "$tmp/server.csr"
  cat > "$tmp/extensions" <<'EOF'
subjectAltName=DNS:console.packetquay.example.test
basicConstraints=critical,CA:FALSE
extendedKeyUsage=serverAuth
keyUsage=critical,digitalSignature,keyEncipherment
EOF
  openssl x509 -req -days 90 -sha256 -in "$tmp/server.csr" -CA "$tmp/ca.pem" \
    -CAkey "$tmp/ca.key" -CAcreateserial -extfile "$tmp/extensions" -out "$tmp/server.pem"
  install -m 0600 "$tmp/server.key" server.key
  install -m 0644 "$tmp/server.pem" "$tmp/ca.pem" .
fi
chmod 0644 ca.pem
