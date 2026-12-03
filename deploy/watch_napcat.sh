#!/bin/bash
# NapCat/网关看门狗：被踢→重建；QQ 进程没了→重启；WS 僵尸→重启网关
STATE=/tmp/napcat_watch_last
cd /opt/bigrobot || exit 0
NOW=$(date +%s)

LOG=$(sudo docker logs --since 10m bigrobot-napcat 2>&1)
if echo "$LOG" | grep -qE 'KickedOffLine|登录已失效|Login Error'; then
  LAST=$(cat "$STATE" 2>/dev/null || echo 0)
  if [ $((NOW-LAST)) -gt 900 ]; then
    echo "$NOW" > "$STATE"
    sudo docker compose --env-file .env -f deploy/docker-compose.yml up -d --force-recreate napcat
    echo "$(date) recreate napcat (kicked)" >> /var/log/napcat-watch.log
    exit 0
  fi
fi

if ! sudo docker exec bigrobot-napcat sh -lc "ps -ef | grep -q '[/]opt/QQ/qq'"; then
  sudo docker compose --env-file .env -f deploy/docker-compose.yml restart napcat
  echo "$(date) restart napcat (no qq proc)" >> /var/log/napcat-watch.log
  exit 0
fi

CONNS=$(sudo docker exec bigrobot-napcat sh -lc "grep -c ':0BB9' /proc/net/tcp6 2>/dev/null || echo 0")
if [ "${CONNS:-0}" -lt 2 ]; then
  sudo docker restart bigrobot-gateway >/dev/null 2>&1
  echo "$(date) restart gateway (ws zombie, conns=$CONNS)" >> /var/log/napcat-watch.log
fi
