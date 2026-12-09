#!/bin/bash
TUNNEL_ID="$1"
[ -z "$TUNNEL_ID" ] && exit 1
while true; do
  sleep 86400
  /usr/local/bin/python3 /root/kidspark/devbridge_ensure.py "$TUNNEL_ID" >>/tmp/devbridge-renew.log 2>&1
done
