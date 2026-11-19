"""
================================================================
s1_area_master.py  |  [1단계] 산 기본 정보표 만들기 (21개 산)
================================================================
[목적]       "산 하나 = 한 줄"인 기본 정보표를 만든다.
             이후 모든 데이터(날씨, 산불, 공지)는 이 표의 mountain_id 로 붙는다.
             대상 = 임상도 전처리 결과에 있는 21개 산 전부.
[입력]       data/master/forest_ratio_v1_seoul.csv  (임상도 전처리 결과, 21개 산)
             data/master/forest_pieces_v1_seoul.gpkg (산별 도형 → 대표 위치 계산)
             config.py 의 MOUNTAINS (산불예보 자치구)
             data/raw/foliage/…xlsx                 (단풍 절정일, 없으면 서울 10년 평균)
             등산로(trails_v3 또는 v1), data/master/terrain.csv (s1_area_terrain.py: 지형지수·경사)
             (v3) forest_ratio_v3.csv 가 있으면 그 비율로 임상지수(FMI) 계산
[출력]       data/master/mountain_master.csv
             mountain_id | mountain_name | lat | lon | point_source | nx | ny
             | fire_area | deciduous_ratio | mixed_ratio | conifer_ratio | broad_ratio | fmi | forest_area_m2
             | peak_date | trail_length_m | elev_mean_m | aspect_idx | position_idx | elev_idx | tmi
             | slope_mean_deg | slope_max_deg | slope_source
[실행]       python src/s1_area_master.py
[참고]       숲 비율은 s1_area_layers.py 결과(forest_ratio_v3.csv)를 쓰고, 없으면 팀 전처리 비율(v2)로 대신한다.
             대표 위치는 경계 버전과 상관없이 v1 서울 경계로 계산한다 (기상 격자 유지).

[전체 흐름]
  STEP 1. 임상도 비율 표 읽기 (21개 산) → 이 표가 "산 목록"의 기준
  STEP 2. config 의 산 정보(자치구) 붙이기 → 빠진 산이 있으면 알려 줌
  STEP 3. 산별 대표 위치(위도·경도) 계산 → 기상청 격자 nx, ny
  STEP 4. 단풍 절정일 붙이기 (엑셀 우선, 없으면 서울 10년 평균)
  STEP 5. 등산로 길이 + DEM 지형지수(TMI)·경사 붙이기 (s1_area_terrain.py 결과)
  STEP 6. 저장 + 검산
"""
import numpy as np
import pandas as pd
import json
from config import (MOUNTAINS, MASTER, FOREST_RATIO_V2_FILE, FOREST_RATIO_FILE, FOREST_VERSION_NOTE, SEOUL_PIECES_V1,
                    EXPANDED_MOUNTAINS, TRAILS_FILE, TERRAIN_FILE, FMI_SCORE, SUMMIT_OVERRIDE, PEAK_DATE_DEFAULT,
                    PEAK_DEFAULT_SOURCE, FOLIAGE_XLSX, ENCODING)
from utils import save_and_check, latlon_to_grid, mountain_points


def build_master():
    # ── STEP 1. 산 목록 = 임상도 전처리 결과 ─────────────────
    has_ratio = FOREST_RATIO_FILE.exists()   # s1_area_layers.py 결과가 있으면 그것, 없으면 팀 전처리 비율
    ratio = pd.read_csv(FOREST_RATIO_FILE if has_ratio else FOREST_RATIO_V2_FILE, encoding=ENCODING)
    ratio["mixed_ratio"] = ratio["mixed_area_m2"] / ratio["forest_area_m2"]
    if not has_ratio:                    # 팀 전처리 표에는 침엽수 비율이 없음 → 숲 − 낙엽활엽수 − 혼효림 으로 근사
        ratio["broad_ratio"] = ratio["deciduous_ratio"]
        ratio["conifer_ratio"] = (1 - ratio["deciduous_ratio"] - ratio["mixed_ratio"]).clip(lower=0)
    # 임상지수 FMI = 활엽수림 2 · 혼효림 3 · 침엽수림 10 의 면적 가중 평균 (국가산불위험예보시스템)
    covered = ratio[["broad_ratio", "mixed_ratio", "conifer_ratio"]].sum(axis=1)
    ratio["fmi"] = (FMI_SCORE["broad"] * ratio["broad_ratio"] + FMI_SCORE["mixed"] * ratio["mixed_ratio"]
                    + FMI_SCORE["conifer"] * ratio["conifer_ratio"]) / covered
    master = ratio[["mountain_id", "mountain_name", "deciduous_ratio", "mixed_ratio", "conifer_ratio", "broad_ratio",
                    "fmi", "forest_area_m2"]].copy()
    master[["deciduous_ratio", "mixed_ratio", "conifer_ratio", "broad_ratio", "fmi"]] = \
        master[["deciduous_ratio", "mixed_ratio", "conifer_ratio", "broad_ratio", "fmi"]].round(4)
    master["ratio_source"] = "서울+경기 1:5,000 임상도" if has_ratio else "v2 팀 전처리 (침엽수 비율은 근사)"
    master["forest_area_m2"] = master["forest_area_m2"].round(1)
    is_expanded = master["mountain_id"].isin(EXPANDED_MOUNTAINS)              # 경기 쪽까지 넓힌 7개 산
    master["forest_version"] = [FOREST_VERSION_NOTE["expanded" if e else "seoul"] for e in is_expanded]
    print(f"  임상도 결과에서 산 {len(master)}개 읽음")

    # ── STEP 2. config 정보 붙이기 ─────────────────────────
    #   딕셔너리 → 표로 바꾼 뒤 merge (엑셀 VLOOKUP)
    info = pd.DataFrame([{"mountain_id": mid, "fire_area": v["fire_area"]}
                         for mid, v in MOUNTAINS.items()])
    master = master.merge(info, on="mountain_id", how="left")
    missing = master.loc[master["fire_area"].isna(), "mountain_name"].tolist()
    if missing:                                   # 전처리에 새 산이 생겼는데 config 에 없을 때
        print(f"  ⚠ config.MOUNTAINS 에 없는 산: {missing} → 자치구를 적어 주세요 (일단 빈칸)")

    # ── STEP 3. 대표 위치 → 격자 ───────────────────────────
    #   ⚠ 경계를 v2(경기 확장)로 바꿔도 대표 위치는 v1 서울 경계로 계산한다.
    #     → 기상 격자(nx, ny)가 바뀌지 않아서 이미 쌓인 기상 기록과 그대로 이어진다.
    points = mountain_points(SEOUL_PIECES_V1, SUMMIT_OVERRIDE)
    master = master.merge(points, on="mountain_id", how="left")
    grids = master.apply(lambda r: latlon_to_grid(r["lat"], r["lon"]), axis=1)   # 행마다 함수 실행
    master["nx"] = [g[0] for g in grids]
    master["ny"] = [g[1] for g in grids]

    # ── STEP 4. 단풍 절정일 ────────────────────────────────
    if FOLIAGE_XLSX.exists():
        peak = pd.read_excel(FOLIAGE_XLSX)[["mountain_id", "peak_date"]]
        peak["peak_date"] = pd.to_datetime(peak["peak_date"]).dt.strftime("%Y-%m-%d")
        master = master.merge(peak, on="mountain_id", how="left")
        master["peak_source"] = "국립수목원 단풍 절정 예측 (잎 50% 기준)"
        no_peak = master["peak_date"].isna()
        master.loc[no_peak, "peak_date"] = PEAK_DATE_DEFAULT          # 엑셀에 없는 산만 기본값
        master.loc[no_peak, "peak_source"] = PEAK_DEFAULT_SOURCE
    else:
        master["peak_date"] = PEAK_DATE_DEFAULT
        master["peak_source"] = PEAK_DEFAULT_SOURCE
        print(f"  ⚠ 단풍 절정일 엑셀이 없어 기본값 {PEAK_DATE_DEFAULT} ({PEAK_DEFAULT_SOURCE})을 씁니다.")

    # ── STEP 5. 등산로 길이 + DEM 지형지수·경사 (s1_area_terrain.py) ──────
    with open(TRAILS_FILE, encoding="utf-8") as f:
        feats = json.load(f)["features"]
    length = pd.DataFrame([f["properties"] for f in feats]).groupby("mountain_id")["clipped_length_m"].sum()
    master["trail_length_m"] = master["mountain_id"].map(length).round(1)        # 등산로 없는 산은 빈칸
    master["trail_source"] = TRAILS_FILE.name
    terrain_cols = ["dem_res_m", "elev_mean_m", "aspect_idx", "position_idx", "elev_idx", "tmi",
                    "slope_mean_deg", "slope_max_deg", "slope_source"]
    if TERRAIN_FILE.exists():
        terrain = pd.read_csv(TERRAIN_FILE, encoding=ENCODING)[["mountain_id"] + terrain_cols]
        master = master.merge(terrain, on="mountain_id", how="left")
        print(f"  지형지수·경사 붙임: {master['tmi'].notna().sum()}개 산 (DEM {terrain['dem_res_m'].dropna().iloc[0]:.0f}m)")
    else:
        for col in terrain_cols:
            master[col] = np.nan
        print("  ⚠ terrain.csv 없음 → 지형지수·경사 빈칸 (먼저 python src/s1_area_terrain.py)")

    # ── STEP 6. 저장 + 검산 ────────────────────────────────
    cols = ["mountain_id", "mountain_name", "lat", "lon", "point_source", "nx", "ny",
            "fire_area", "deciduous_ratio", "mixed_ratio", "conifer_ratio", "broad_ratio", "fmi", "ratio_source",
            "forest_area_m2", "forest_version", "peak_date", "peak_source", "trail_length_m", "trail_source",
            "dem_res_m", "elev_mean_m", "aspect_idx", "position_idx", "elev_idx", "tmi",
            "slope_mean_deg", "slope_max_deg", "slope_source"]
    return save_and_check(master[cols].sort_values("mountain_id"), MASTER / "mountain_master.csv")


if __name__ == "__main__":
    print("[1단계] 산 기본 정보표 만들기")
    result = build_master()
    print(result[["mountain_id", "mountain_name", "lat", "lon", "nx", "ny",
                  "fire_area", "deciduous_ratio"]].to_string(index=False))
    print(f"\n  기상 격자 수: {result[['nx', 'ny']].drop_duplicates().shape[0]}개 (같은 격자는 한 번만 요청)")
