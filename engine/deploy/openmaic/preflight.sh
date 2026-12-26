#!/usr/bin/env bash
# OpenMAIC 一键启 · 预检（CR-MEIYU-10）
#
# 职责：
#   1. 检查 docker 可用
#   2. 若 openmaic.env 缺，则从 .example 复制并提示填密钥
#   3. 预拉镜像（镜像标签可通过 OPENMAIC_IMAGE 覆盖）
#   4. docker compose up -d 并轮询健康
#   5. 输出 OneTake 侧需要配置的环境变量提示
#
# 用法：
#   bash deploy/openmaic/preflight.sh              # 全流程
#   bash deploy/openmaic/preflight.sh --check-only # 只体检，不启
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE="$HERE/docker-compose.yml"
ENV_FILE="$HERE/openmaic.env"
ENV_EXAMPLE="$HERE/openmaic.env.example"
PORT="${OPENMAIC_PORT:-18080}"
CHECK_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --check-only) CHECK_ONLY=1 ;;
  esac
done

log() { echo "[openmaic-preflight] $*"; }
die() { echo "[openmaic-preflight] ERROR: $*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || die "docker 未安装或未在 PATH 中"
docker compose version >/dev/null 2>&1 || die "需要 docker compose v2（docker-compose v1 已停服）"

if [[ ! -f "$ENV_FILE" ]]; then
  log "未找到 $ENV_FILE"
  [[ -f "$ENV_EXAMPLE" ]] || die "模板缺失：$ENV_EXAMPLE"
  cp "$ENV_EXAMPLE" "$ENV_FILE"
  log "已从 openmaic.env.example 复制；请编辑并填入 OPENMAIC_GATEWAY_KEY / OPENAI_API_KEY 后重跑。"
  exit 2
fi

# 检查关键 env 非占位
if grep -qE '^OPENAI_API_KEY=replace-with' "$ENV_FILE"; then
  die "OPENAI_API_KEY 仍是占位 replace-with-...，请先在 $ENV_FILE 填入真实值"
fi

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  log "--check-only：预检通过（compose $COMPOSE，env $ENV_FILE，port $PORT）"
  exit 0
fi

log "拉取镜像（如已缓存则跳过）"
docker compose -f "$COMPOSE" --env-file "$ENV_FILE" pull || log "pull 失败，将使用本地 build（若配置了 build 块）"

log "启动 OpenMAIC 容器（端口 $PORT）"
docker compose -f "$COMPOSE" --env-file "$ENV_FILE" up -d

log "等待健康（最长 180s）"
deadline=$((SECONDS + 180))
until curl -fsS "http://127.0.0.1:${PORT}/" >/dev/null 2>&1; do
  if (( SECONDS > deadline )); then
    log "健康检查超时，打印最近日志："
    docker logs --tail=120 onetake-openmaic || true
    die "OpenMAIC 启动失败"
  fi
  sleep 3
done

cat <<EOF
[openmaic-preflight] ✔ OpenMAIC 已就绪：http://127.0.0.1:${PORT}/

将下列写入 OneTake .env / systemd EnvironmentFile：
  MEIYU_CLASSROOM_BACKEND=openmaic
  OPENMAIC_BASE_URL=http://127.0.0.1:${PORT}
  OPENMAIC_CHAT_PATH=/api/chat
  OPENMAIC_GATEWAY_KEY=<与容器 OPENAI_API_KEY 同值>
  MEIYU_EDU_POLICY_REF=edu.cn-only.v1
然后重启 OneTake 主服务。

验证：在 /meiyu/classroom 进入任意课，观察开发工具 Network 中
       /api/meiyu/classroom/turn 返回的 SSE 是否出现 event: teacher / event: done。
EOF
