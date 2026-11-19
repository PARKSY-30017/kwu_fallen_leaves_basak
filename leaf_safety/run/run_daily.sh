#!/bin/bash
# 하루 1번: 과거 기상 채우기 → 단기예보 → 합치기 → 점수   (실행: bash run/run_daily.sh)
cd "$(dirname "$0")/.."
python3 src/s2_weather.py --backfill || echo "과거 기상 채우기 실패 - 계속 진행"
python3 src/s2_forecast.py || echo "단기예보 수집 실패 - 계속 진행"
python3 src/s3_merge_daily.py || exit 1
python3 src/s4_score.py || exit 1
echo "완료: python3 -m streamlit run src/app.py 로 화면 확인"
