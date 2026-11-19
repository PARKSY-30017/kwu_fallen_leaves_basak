#!/bin/bash
# 처음 한 번: 구역(임상도·등산로·DEM) → 산 기본표 → 합치기 → 점수 → 검증   (실행: bash run/run_all_setup.sh)
cd "$(dirname "$0")/.."
python3 src/s1_area_layers.py && python3 src/s1_area_terrain.py && python3 src/s1_area_master.py || exit 1
python3 src/s3_merge_daily.py && python3 src/s4_score.py || exit 1
python3 src/s5_check_fire.py
echo "완료: python3 -m streamlit run src/app.py"
