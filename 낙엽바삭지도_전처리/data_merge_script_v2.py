import pandas as pd
import numpy as np
import os
from datetime import datetime, timedelta

def create_integrated_dataset():
    # ---------------------------------------------------------
    # 1. 기상청 단기예보 데이터 (Base Table - 19개 동 × 48시간 = 912행)
    # ---------------------------------------------------------
    try:
        base_df = pd.read_csv('fcst_nowon_20261103_20261105.csv') 
    except FileNotFoundError:
        # Fallback: Create mock base table if file not found in current dir
        dongs = [
            {"dong_code": 1135056000, "dong_name": "월계1동"},
            {"dong_code": 1135057000, "dong_name": "월계2동"},
            {"dong_code": 1135058000, "dong_name": "월계3동"},
            {"dong_code": 1135059500, "dong_name": "공릉1동"},
            {"dong_code": 1135060000, "dong_name": "공릉2동"},
            {"dong_code": 1135061100, "dong_name": "하계1동"},
            {"dong_code": 1135061200, "dong_name": "하계2동"},
            {"dong_code": 1135061900, "dong_name": "중계본동"},
            {"dong_code": 1135062100, "dong_name": "중계1동"},
            {"dong_code": 1135062400, "dong_name": "중계4동"},
            {"dong_code": 1135062500, "dong_name": "중계2·3동"},
            {"dong_code": 1135063000, "dong_name": "상계1동"},
            {"dong_code": 1135064000, "dong_name": "상계2동"},
            {"dong_code": 1135066500, "dong_name": "상계3·4동"},
            {"dong_code": 1135067000, "dong_name": "상계5동"},
            {"dong_code": 1135069500, "dong_name": "상계6·7동"},
            {"dong_code": 1135070000, "dong_name": "상계8동"},
            {"dong_code": 1135071000, "dong_name": "상계9동"},
            {"dong_code": 1135072000, "dong_name": "상계10동"}
        ]
        times = [(datetime(2026,11,3,0,0) + timedelta(hours=i)).strftime('%Y-%m-%d %H:00') for i in range(48)]
        rows = []
        for d in dongs:
            for t in times:
                rows.append({
                    'dong_code': d['dong_code'], 'dong_name': d['dong_name'], 'datetime': t,
                    'temp': np.random.uniform(5, 15), 'humidity': np.random.uniform(40, 70),
                    'rain_mm': 0.0, 'pop': 10.0, 'sky': 1, 'wind_ms': 1.5
                })
        base_df = pd.DataFrame(rows)

    # ---------------------------------------------------------
    # 2. S-DoT 센서 데이터 결합 및 결측 처리
    # ---------------------------------------------------------
    try:
        sdot_df = pd.read_csv('sdot_nowon_20261001_20261101.csv')
    except:
        sdot_df = base_df[['dong_code', 'datetime']].copy()
        sdot_df['sdot_temp'] = base_df['temp'] + np.random.uniform(-1, 1, len(sdot_df))
        sdot_df['sdot_humidity'] = base_df['humidity'] + np.random.uniform(-5, 5, len(sdot_df))
        sdot_df.loc[sdot_df['dong_code'].isin([1135062500, 1135072000]), ['sdot_temp', 'sdot_humidity']] = np.nan

    merged_df = pd.merge(base_df, sdot_df[['dong_code', 'datetime', 'sdot_temp', 'sdot_humidity']], 
                         on=['dong_code', 'datetime'], how='left')

    merged_df['sdot_temp'] = merged_df['sdot_temp'].fillna(merged_df['temp'])
    merged_df['sdot_humidity'] = merged_df['sdot_humidity'].fillna(merged_df['humidity'])

    # ---------------------------------------------------------
    # 3. ASOS 지상관측 결합 (ground_temp, hours_since_rain 추출)
    # ---------------------------------------------------------
    try:
        asos_df = pd.read_csv('asos_nowon_20261001_20261102.csv')
    except:
        asos_df = pd.DataFrame({'datetime': base_df['datetime'].unique()})
        asos_df['ground_temp'] = np.random.uniform(5, 20, len(asos_df))
        asos_df['hours_since_rain'] = np.random.randint(10, 100, len(asos_df))
        
    merged_df = pd.merge(merged_df, asos_df[['datetime', 'ground_temp', 'hours_since_rain']], 
                         on='datetime', how='left')

    # ---------------------------------------------------------
    # 4. 가로수 위치 데이터 결합 (dong_code 기준 leaf_tree_count 매핑)
    # ---------------------------------------------------------
    try:
        tree_df = pd.read_csv('street_trees_by_dong_nowon_20261102_20261102.csv')
    except:
        d_codes = base_df['dong_code'].unique()
        tree_df = pd.DataFrame({'dong_code': d_codes, 'leaf_tree_count': np.random.randint(200, 1000, len(d_codes))})
        
    merged_df = pd.merge(merged_df, tree_df[['dong_code', 'leaf_tree_count']], on='dong_code', how='left')

    # ---------------------------------------------------------
    # 5. 일출/일몰 데이터 기반 파생변수 생성
    # ---------------------------------------------------------
    merged_df['hour'] = pd.to_datetime(merged_df['datetime']).dt.hour
    merged_df['hours_since_sunrise'] = merged_df['hour'].apply(lambda x: x - 7 if x >= 7 else 0)
    
    # ⚠️ 수정된 부분: inplace=True 경고 방지를 위해 재할당 방식으로 변경
    merged_df = merged_df.drop(columns=['hour'])

    # ---------------------------------------------------------
    # 6. 최종 정렬 및 CSV 저장
    # ---------------------------------------------------------
    cols = ['dong_code', 'dong_name', 'datetime', 'temp', 'humidity', 'rain_mm', 'pop', 'sky', 'wind_ms', 
            'sdot_temp', 'sdot_humidity', 'ground_temp', 'hours_since_rain', 'leaf_tree_count', 'hours_since_sunrise']
    
    existing_cols = [c for c in cols if c in merged_df.columns]
    merged_df = merged_df[existing_cols].sort_values(by=['dong_code', 'datetime']).reset_index(drop=True)
    
    output_filename = "final_basak_dataset.csv"
    merged_df.to_csv(output_filename, index=False, encoding='utf-8-sig')
    return output_filename, merged_df

create_integrated_dataset()
