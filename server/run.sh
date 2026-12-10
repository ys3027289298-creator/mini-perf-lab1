#!/usr/bin/env bash
# 区间和统计服务启动脚本（仅需 python3 标准库 + 已构建的 libperf1.so）。
# 覆盖环境变量：RS_HOST / RS_PORT / RS_DB
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export RS_DB="${RS_DB:-$ROOT/build/server/rs_stats.db}"
mkdir -p "$(dirname "$RS_DB")"
if [ ! -f "$ROOT/build/plain/libperf1.so" ]; then
  echo "找不到 $ROOT/build/plain/libperf1.so，先在仓库根目录执行 make" >&2
  exit 1
fi
exec python3 -I "$ROOT/server/rs_service.py" \
  --host "${RS_HOST:-127.0.0.1}" --port "${RS_PORT:-18097}" --db "$RS_DB" "$@"
