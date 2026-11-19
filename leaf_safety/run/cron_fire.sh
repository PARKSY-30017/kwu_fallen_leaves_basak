#!/bin/bash
# 예약 실행용(12:10, 18:10): 공식 산불위험예보 수집 (검증·참고용)
cd "$(dirname "$0")/.."
echo "===== $(date '+%Y-%m-%d %H:%M') 산불예보 수집 ====="
python3 src/s2_fire_official.py
python3 src/s3_merge_daily.py > /dev/null && python3 src/s4_score.py > /dev/null && echo "  앱 데이터 갱신 완료"
