#!/bin/bash
# 맥 자동 예약 등록 (bash run/install_cron.sh) / 해제 (bash run/install_cron.sh --remove)
#   매일 11:50·12:50·13:50·17:50 기상 수집, 12:10·18:10 산불예보, 10:30 하루 정리
#   ⚠ 원래 팀플/leaf_safety 폴더에 예약이 이미 있으면 같은 시간에 두 번 수집됨 → 한쪽만 쓰기
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY_DIR="$(dirname "$(command -v python3)")"
MARK="# leaf_safety_clean"
ENV="PATH=\"$PY_DIR:/usr/bin:/bin\""
crontab -l 2>/dev/null | grep -v "$MARK" > /tmp/leaf_cron.txt
if [ "$1" != "--remove" ]; then
  mkdir -p "$ROOT/data/log"
  cat >> /tmp/leaf_cron.txt <<CRON
50 11,12,13,17 * * * cd "$ROOT" && $ENV bash run/cron_hourly.sh >> data/log/cron.log 2>&1 $MARK
10 12,18 * * * cd "$ROOT" && $ENV bash run/cron_fire.sh >> data/log/cron.log 2>&1 $MARK
30 10 * * * cd "$ROOT" && $ENV bash run/run_daily.sh >> data/log/cron.log 2>&1 $MARK
CRON
fi
crontab /tmp/leaf_cron.txt && rm /tmp/leaf_cron.txt
echo "등록된 예약:"; crontab -l 2>/dev/null | grep "$MARK" || echo "  (없음)"
