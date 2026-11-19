"""
================================================================
s1_area_terrain.py  |  [1단계 · v3] DEM → 산별 지형지수(TMI) · 경사
================================================================
[목적]       DEM(수치표고모델: 칸마다 해발 높이)으로 산마다
               ① 산불 지형지수 TMI  = 방위 + 발화지점(산 안 상대 높이) + 고도  (국가산불위험예보시스템 표)
               ② 미끄러움 경사      = 등산로를 따라 잰 평균·최대 경사 (등산로가 없는 산은 산 전체 평균)
             를 계산한다.
[입력]       data/raw/dem/*.tif, *.img      (여러 장이면 이어 붙임. 지금은 국토지리정보원 90m 도엽 4장)
             data/master/mountain_boundary.gpkg
             등산로: data/master/trails_v3.geojson (없으면 trails_v1_seoul.geojson)
[출력]       data/master/terrain.csv
             mountain_id | dem_res_m | elev_mean_m | elev_max_m | aspect_idx | position_idx | elev_idx | tmi
             | slope_mean_deg | slope_max_deg | slope_source | cells
[실행]       python src/s1_area_terrain.py
[필요]       pip install rasterio

[계산 방법]
  · 경사·방위: 칸마다 옆 칸과의 높이 차 (numpy.gradient)
      경사 = atan(√(동서 기울기² + 남북 기울기²)),  방위 = 내리막이 향하는 방향 (북 0°, 시계 방향)
  · 발화지점 위치: 산 안에서 (높이 − 산 최저) ÷ (산 최고 − 산 최저) → 0.8 이상 산정 … 0.2 미만 산록하부  (프로젝트 가정)
  · 산 지수 = 산 안 칸들의 평균. 방위는 경사 2° 미만(평지) 칸을 뺀다.
  · TMI(0~10) = (방위 + 위치 + 고도) ÷ 15 × 10   ← 기상·임상지수처럼 최대 10 으로 맞춤 (프로젝트 가정)
[전체 흐름]
  STEP 1. DEM 이어 붙이기 → EPSG:5179 (미터)
  STEP 2. 경사·방위 계산
  STEP 3. 산마다 칸 고르기(경계 안) → 방위·위치·고도 지수 → TMI
  STEP 4. 등산로 위 경사 (선 위에 일정 간격으로 점을 찍어 그 칸의 경사를 읽음)
  STEP 5. 저장
"""
import json
import numpy as np
import pandas as pd
import geopandas as gpd
from config import (DEM_DIR, BOUNDARY_FILE, TRAILS_FILE, TERRAIN_FILE, ASPECT_SCORE, POSITION_SCORE,
                    ELEV_SCORE, FLAT_DEG)
from utils import save_and_check

CRS = 5179
DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def load_dem():
    """STEP 1. DEM 파일 전부 → 하나의 배열 (EPSG:5179). 빈 값은 NaN."""
    import rasterio
    from rasterio.merge import merge
    from rasterio.vrt import WarpedVRT
    files = sorted(list(DEM_DIR.glob("*.tif")) + list(DEM_DIR.glob("*.img")))
    if not files:
        raise SystemExit(f"DEM 파일이 없습니다: {DEM_DIR} 에 .tif 또는 .img 를 넣어 주세요.")
    srcs = [rasterio.open(p) for p in files]
    vrts = [s if s.crs and s.crs.to_epsg() == CRS else WarpedVRT(s, crs=f"EPSG:{CRS}") for s in srcs]
    arr, transform = merge(vrts, nodata=-9999)
    z = arr[0].astype("float64")
    z[(z <= -9000) | (z > 3000)] = np.nan
    res = transform.a
    print(f"  DEM {len(files)}장 → {z.shape[1]}×{z.shape[0]}칸, 칸 크기 {res:.0f}m")
    return z, transform, res


def slope_aspect(z, res):
    """STEP 2. 경사(°)와 방위(°, 내리막 방향, 북 0° 시계 방향)."""
    gy, gx = np.gradient(z, res)              # gy: 아래(남) 방향 기울기, gx: 오른쪽(동) 방향 기울기
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    aspect = (np.degrees(np.arctan2(-gx, gy)) + 360) % 360
    return slope, aspect


def score_of(value, table):
    """(기준값, 지수) 표에서 value 이상인 첫 기준의 지수 (큰 기준부터)."""
    for row in table:
        if value >= row[0]:
            return row[1]
    return table[-1][1]


def mountain_cells(bound, transform, shape):
    """산마다 경계 안 칸 (작은 산도 최소 1칸은 잡히도록 all_touched)."""
    from rasterio.features import geometry_mask
    for _, b in bound.iterrows():
        inside = ~geometry_mask([b.geometry], out_shape=shape, transform=transform, all_touched=True)
        yield b["mountain_id"], inside


def trail_slopes(trails, slope, transform, res):
    """STEP 4. 등산로 위 경사: 선 위에 칸 크기의 절반 간격으로 점을 찍고, 그 점이 있는 칸의 경사를 모은다."""
    from rasterio.transform import rowcol
    out = {}
    for mid, g in trails.groupby("mountain_id"):
        vals = []
        for line in g.geometry:
            n = max(int(line.length // (res / 2)), 1)
            pts = [line.interpolate(i / n, normalized=True) for i in range(n + 1)]
            rows, cols = rowcol(transform, [p.x for p in pts], [p.y for p in pts])
            for r, c in zip(rows, cols):
                if 0 <= r < slope.shape[0] and 0 <= c < slope.shape[1] and not np.isnan(slope[r, c]):
                    vals.append(slope[r, c])
        if vals:
            out[mid] = (float(np.mean(vals)), float(np.max(vals)))
    return out


def build():
    print("[1단계 · v3] DEM → 지형지수 · 경사")
    z, transform, res = load_dem()                                         # STEP 1
    slope, aspect = slope_aspect(z, res)                                   # STEP 2
    bound = gpd.read_file(BOUNDARY_FILE).to_crs(CRS)
    bound = bound.dissolve(by="mountain_id").reset_index()

    rows = []
    for mid, inside in mountain_cells(bound, transform, z.shape):          # STEP 3
        cell = inside & ~np.isnan(z)
        if not cell.any():
            print(f"  ⚠ {mid}: DEM 범위 밖 → 빈칸")
            rows.append({"mountain_id": mid, "cells": 0})
            continue
        h = z[cell]
        lo, hi = h.min(), h.max()
        rel = (h - lo) / (hi - lo) if hi > lo else np.zeros_like(h)
        pos_idx = np.array([score_of(v, POSITION_SCORE) for v in rel])
        elev_idx = np.array([score_of(v, ELEV_SCORE) for v in h])
        sl, asp = slope[cell], aspect[cell]
        tilted = sl >= FLAT_DEG
        dirs = ((asp[tilted] + 22.5) // 45).astype(int) % 8                 # 0=N, 1=NE, … 7=NW
        asp_idx = np.array([ASPECT_SCORE[DIRS[d]] for d in dirs])
        a = asp_idx.mean() if len(asp_idx) else np.nan
        p, e = pos_idx.mean(), elev_idx.mean()
        rows.append({"mountain_id": mid, "dem_res_m": round(res), "cells": int(cell.sum()),
                     "elev_mean_m": round(float(h.mean()), 1), "elev_max_m": round(float(hi), 1),
                     "aspect_idx": round(a, 2), "position_idx": round(p, 2), "elev_idx": round(e, 2),
                     "tmi": round((np.nan_to_num(a, nan=np.nanmean(list(ASPECT_SCORE.values()))) + p + e) / 15 * 10, 2),
                     "slope_area_mean_deg": round(float(np.nanmean(sl)), 1)})
    terrain = pd.DataFrame(rows)

    # STEP 4. 등산로 위 경사 (등산로가 없는 산은 산 전체 평균 경사로 대신)
    with open(TRAILS_FILE, encoding="utf-8") as f:
        trails = gpd.GeoDataFrame.from_features(json.load(f)["features"], crs=4326).to_crs(CRS)
    ts = trail_slopes(trails, slope, transform, res)
    terrain["slope_mean_deg"] = terrain["mountain_id"].map(lambda m: round(ts[m][0], 1) if m in ts else np.nan)
    terrain["slope_max_deg"] = terrain["mountain_id"].map(lambda m: round(ts[m][1], 1) if m in ts else np.nan)
    terrain["slope_source"] = np.where(terrain["slope_mean_deg"].notna(), f"등산로 위 ({TRAILS_FILE.name})", "산 전체 평균 (등산로 자료 없음)")
    no_trail = terrain["slope_mean_deg"].isna()
    terrain.loc[no_trail, "slope_mean_deg"] = terrain.loc[no_trail, "slope_area_mean_deg"]
    print(f"  등산로 경사: {(~no_trail).sum()}개 산 · 산 전체 평균으로 대신: {no_trail.sum()}개 산")
    return save_and_check(terrain, TERRAIN_FILE)                           # STEP 5


if __name__ == "__main__":
    t = build()
    print(t[["mountain_id", "elev_mean_m", "aspect_idx", "position_idx", "elev_idx", "tmi", "slope_mean_deg", "slope_source"]].to_string(index=False))
