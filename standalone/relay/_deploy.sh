#!/bin/bash
set -e
ENVFILE=/etc/zhs-relay.env
cp "$ENVFILE" "$ENVFILE.bak.$(date +%Y%m%d%H%M%S)"
sed -i '/^RELAY_TOKEN=/d;/^DAILY_LIMIT=/d' "$ENVFILE"
grep -q '^CODE_DB=' "$ENVFILE"          || printf 'CODE_DB=/opt/zhs-relay/codes.db\n' >> "$ENVFILE"
grep -q '^GLOBAL_DAILY_CAP=' "$ENVFILE" || printf 'GLOBAL_DAILY_CAP=3000\n' >> "$ENVFILE"
grep -q '^MAX_TOKENS_CAP=' "$ENVFILE"   || printf 'MAX_TOKENS_CAP=1200\n' >> "$ENVFILE"
chmod 600 "$ENVFILE"
echo "--- env now ---"
sed -e 's/\(KEY=\).*/\1<masked>/' "$ENVFILE"
echo "--- files ---"
ls -l /opt/zhs-relay/
echo "--- restart ---"
systemctl restart zhs-relay
sleep 2
systemctl is-active zhs-relay
journalctl -u zhs-relay -n 8 --no-pager | tail -8
