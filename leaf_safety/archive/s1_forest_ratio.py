"""
================================================================
s1_forest_ratio.py  |  [1단계 · v2 전처리 팀용] 산별 낙엽활엽수 비율 (서울 + 경기)
================================================================
[목적]       s1_boundary.py 로 만든 산 경계 안의 임상도를 잘라서,
             산마다 "낙엽활엽수림 면적 ÷ 입목지 면적"을 계산한다.
             계산 정의는 v1(서울) 전처리와 똑같다. 임상도가 서울+경기로 늘어난 것만 다르다.
[입력]       data/master/mountain_boundary_auto.gpkg
             config.FOREST_FILES 의 임상도 SHP (11.shp 서울, 41.shp 경기)
[출력]       data/master/forest_ratio_v2_auto.csv   ← v1 과 같은 열 이름
             data/master/forest_ratio_v2_auto_by_sido.csv          ← 서울/경기 나눠 본 면적
[실행]       python src/s1_forest_ratio.py
             (끝나면 config.py 의 FOREST_RATIO_FILE 을 v2 로 바꾸고
              s1_mountain_master.py 를 다시 실행)

[계산 정의]  (v1 README 와 동일)
  분모  입목지 면적        STORUNST == 1   (열이 없으면 FRTP_CD 1·2·3 을 입목지로 봄)
  분자  낙엽활엽수림 면적   FRTP_CD == 2  그리고  KOFTR_GROU 가 30~49
  별도  혼효림 면적         FRTP_CD == 3   (분자에 넣지 않음)
  참고  혼효림 절반 포함 비율 = (낙엽활엽 + 혼효×0.5) ÷ 입목지   → 민감도 확인용

[전체 흐름]
  STEP 1. 산 경계 읽기
  STEP 2. 임상도(서울, 경기) 읽어서 이어 붙이기
  STEP 3. 산 경계와 겹치는 부분만 잘라내기 (overlay = 교집합)
  STEP 4. 조각마다 면적과 분류(입목지? 낙엽활엽? 혼효?) 열 만들기
  STEP 5. 산별 합계(groupby) → 비율
  STEP 6. 저장 + 검산
"""
import pandas as pd
import geopandas as gpd
from config import MASTER, FOREST_FILES
from utils import save_and_check

CRS_METER = 5179


def compute_ratio(boundary_path=MASTER / "mountain_boundary_auto.gpkg", forest_files=FOREST_FILES):
    # ── STEP 1 ────────────────────────────────────────────
    boundary = gpd.read_file(boundary_path).to_crs(CRS_METER)
    boundary = boundary[["mountain_id", "mountain_name", "geometry"]]

    # ── STEP 2 ────────────────────────────────────────────
    parts = []
    for path, sido in forest_files:
        if not path.exists():
            print(f"  ⚠ 임상도 없음: {path}  (이 지역은 계산에서 빠집니다)")
            continue
        f = gpd.read_file(path).to_crs(CRS_METER)
        f["sido"] = sido                                  # 서울/경기 표시
        parts.append(f)
    forest = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=CRS_METER)

    # ── STEP 3. 교집합 ─────────────────────────────────────
    #   how="intersection": 산 경계 '안쪽'에 있는 임상도 부분만 남긴다.
    #   결과 한 줄 = (어느 산) × (어느 임상도 조각)이 겹친 작은 조각
    pieces = gpd.overlay(forest, boundary, how="intersection")

    # ── STEP 4. 면적 + 분류 열 (10주차 Derived Columns) ─────
    pieces["area_m2"] = pieces.area
    frtp = pieces["FRTP_CD"].astype(int)
    group = pd.to_numeric(pieces["KOFTR_GROU"], errors="coerce")
    if "STORUNST" in pieces.columns:
        pieces["is_forest"] = pieces["STORUNST"].astype(int) == 1
    else:
        pieces["is_forest"] = frtp.isin([1, 2, 3])
    pieces["is_deciduous"] = pieces["is_forest"] & (frtp == 2) & group.between(30, 49)
    pieces["is_mixed"]     = pieces["is_forest"] & (frtp == 3)
    pieces["is_conifer"]   = pieces["is_forest"] & (frtp == 1)

    # 조건이 True 인 조각의 면적만 남기고 나머지는 0  → groupby 로 한 번에 합산
    for name in ["forest", "deciduous", "mixed", "conifer"]:
        pieces[f"{name}_area_m2"] = pieces["area_m2"].where(pieces[f"is_{name}"], 0)

    # ── STEP 5. 산별 합계 → 비율 ────────────────────────────
    cols = ["forest_area_m2", "deciduous_area_m2", "mixed_area_m2", "conifer_area_m2"]
    ratio = pieces.groupby(["mountain_id", "mountain_name"])[cols].sum().reset_index()
    ratio["deciduous_ratio"] = ratio["deciduous_area_m2"] / ratio["forest_area_m2"]
    ratio["deciduous_ratio_mixhalf"] = (
        ratio["deciduous_area_m2"] + 0.5 * ratio["mixed_area_m2"]) / ratio["forest_area_m2"]
    ratio[cols] = ratio[cols].round(1)
    ratio[["deciduous_ratio", "deciduous_ratio_mixhalf"]] = \
        ratio[["deciduous_ratio", "deciduous_ratio_mixhalf"]].round(4)

    by_sido = pieces.groupby(["mountain_id", "mountain_name", "sido"])[cols].sum().round(1).reset_index()

    # ── STEP 6. 저장 + 검산 ─────────────────────────────────
    save_and_check(ratio, MASTER / "forest_ratio_v2_auto.csv")
    save_and_check(by_sido, MASTER / "forest_ratio_v2_auto_by_sido.csv")
    return ratio


if __name__ == "__main__":
    print("[1단계] 산별 낙엽활엽수 비율 (v2)")
    print(compute_ratio())
    print("\n다음 할 일: config.py 의 FOREST_RATIO_FILE 을 v2 로 바꾸고 s1_mountain_master.py 재실행")
