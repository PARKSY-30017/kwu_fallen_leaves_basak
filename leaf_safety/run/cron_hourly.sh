#!/bin/bash
# 예약 실행용(하루 4번): 초단기실황 + 단기예보 수집 (+ 오늘 공식 산불예보가 없으면 수집) → 합치기·점수
cd "$(dirname "$0")/.."
echo "===== $(date '+%Y-%m-%d %H:%M') 기상 수집 ====="
python3 src/s2_weather.py
python3 src/s2_forecast.py > /dev/null && echo "  단기예보 갱신"
python3 src/s2_fire_official.py --if-missing
python3 src/s3_merge_daily.py > /dev/null && python3 src/s4_score.py > /dev/null && echo "  앱 데이터 갱신 완료"
