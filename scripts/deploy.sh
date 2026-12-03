#!/usr/bin/env bash
# 直传部署：服务器到 GitHub/GitCode 的网络都不可靠，git pull 会静默失败，
# 之前因此出现过「本地修好、线上还是老代码」。这里以本地工作区为准整包覆盖。
# 用法：DEPLOY_HOST=111.230.73.127 DEPLOY_USER=ubuntu ./scripts/deploy.sh
set -euo pipefail
HOST=${DEPLOY_HOST:?需要 DEPLOY_HOST}
USER=${DEPLOY_USER:-ubuntu}
REMOTE=${DEPLOY_REMOTE:-/opt/bigrobot}

tar czf - core gateway tests | ssh "$USER@$HOST" "sudo tar xzf - -C $REMOTE"
# executor 镜像基于 slim，缺 procps 会导致 df/ps 直接“命令不存在”；容器重建后补装。
ssh "$USER@$HOST" "sudo docker exec -u root bigrobot-executor apt-get install -y -qq procps >/dev/null 2>&1 || true"
ssh "$USER@$HOST" "sudo docker restart bigrobot-core >/dev/null; sudo docker restart bigrobot-gateway >/dev/null; sleep 10; curl -s -m 5 http://127.0.0.1:8010/healthz"
echo
