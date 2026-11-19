"""
================================================================
s5_check_boundary.py  |  [5단계 · 검증6] 북한산 분석 경계 vs 공식 국립공원 경계
================================================================
[목적]       북한산 분석 경계(팀 전처리: 서울 공원구역 + OSM 숲 직접 선택)가
             공식 "북한산국립공원" 범위와 얼마나 맞는지 확인한다.
             OSM 으로 만든 경계를 OSM 으로 검증할 수는 없으므로, 독립된 공식 자료를 쓴다.
[입력]       data/master/mountain_boundary.gpkg                       (산 경계)
             data/raw/boundary/natural_park/LSMD_CONT_UM102_11_*.shp  (브이월드 자연공원 용도지구, 서울)
             data/raw/boundary/natural_park/LSMD_CONT_UM102_41_*.shp  (같은 자료, 경기)
[출력]       outputs/검증6_북한산_경계.csv
             outputs/검증6_북한산_경계.png
[실행]       python src/s5_check_boundary.py

[자연공원 용도지구 파일 읽는 법]
  · 공원 이름 열이 거의 비어 있어서, 시군구 코드(COL_ADM_SE)로 북한산국립공원 조각을 고른다.
      서울 파일 = 전부 북한산국립공원 (서울에 있는 국립공원은 북한산 하나)
      경기 파일 = 고양(41280)·의정부(41150)·양주(41630)  ← 남한산성·수리산 등 다른 공원 제외
  · 북한산국립공원 안에는 도봉산·사패산이 함께 있다. 우리 북한산(M012)은 도봉산을 따로 떼지 않았으므로
    "북한산 쪽"(도봉구·의정부·양주 제외)과 "국립공원 전체" 두 가지로 비교한다.
  · 한글 속성은 EUC-KR(cp949) 로 저장되어 있다.

[지표]
  정밀도 = (우리 경계 ∩ 국립공원) / 우리 경계       → 우리 경계 중 공식 공원 안에 들어가는 비율
  재현율 = (우리 경계 ∩ 국립공원) / 국립공원       → 공식 공원 중 우리가 잡은 비율
  IoU    = (우리 ∩ 국립공원) / (우리 ∪ 국립공원)   → 두 모양이 얼마나 같은지 (1 = 똑같음)

[전체 흐름]
  STEP 1. 국립공원 조각 고르기 (시군구 코드) → 하나로 합치기
  STEP 2. 우리 북한산 경계 읽기
  STEP 3. 지표 계산 (전체 / 북한산 쪽)
  STEP 4. 표 + 지도 저장
"""
import geopandas as gpd
import matplotlib.pyplot as plt
import pandas as pd
from config import RAW, BOUNDARY_FILE, OUTPUTS
from utils import save_and_check, set_korean_font

PARK_DIR = RAW / "boundary" / "natural_park"
BUKHAN_GG_CODES = ["41280", "41150", "41630"]          # 고양, 의정부, 양주
DOBONG_SIDE_CODES = ["11320", "41150", "41630"]        # 도봉구, 의정부, 양주 → 도봉산·사패산 쪽


def load_park():
    """STEP 1. 서울·경기 자연공원 용도지구에서 북한산국립공원 조각만 골라 EPSG:5179 로."""
    seoul = gpd.read_file(next(PARK_DIR.glob("LSMD_CONT_UM102_11_*.shp")), encoding="cp949")
    gg = gpd.read_file(next(PARK_DIR.glob("LSMD_CONT_UM102_41_*.shp")), encoding="cp949")
    gg = gg[gg["COL_ADM_SE"].astype(str).isin(BUKHAN_GG_CODES)]
    park = pd.concat([seoul, gg.to_crs(seoul.crs)], ignore_index=True).to_crs(5179)
    park["geometry"] = park.buffer(0)                                # 꼬인 도형 바로잡기
    park["side"] = park["COL_ADM_SE"].astype(str).isin(DOBONG_SIDE_CODES).map({True: "도봉산 쪽", False: "북한산 쪽"})
    return park


def scores(ours, park):
    inter = ours.intersection(park).area
    return {"우리_면적_km2": round(ours.area / 1e6, 2), "공원_면적_km2": round(park.area / 1e6, 2),
            "겹친_면적_km2": round(inter / 1e6, 2),
            "정밀도": round(inter / ours.area, 3), "재현율": round(inter / park.area, 3),
            "IoU": round(inter / ours.union(park).area, 3)}


def validate():
    print("[검증6] 북한산 경계 vs 북한산국립공원")
    park = load_park()
    ours = gpd.read_file(BOUNDARY_FILE).to_crs(5179)
    ours = ours[ours["mountain_id"] == "M012"].union_all()           # STEP 2

    whole = park.union_all()                                          # STEP 3
    bukhan_side = park[park["side"] == "북한산 쪽"].union_all()
    rows = [{"비교": "국립공원 전체 (도봉산 포함)", **scores(ours, whole)},
            {"비교": "북한산 쪽만 (도봉구·의정부·양주 제외)", **scores(ours, bukhan_side)}]
    table = pd.DataFrame(rows)
    outside = ours.difference(whole).area / 1e6
    print(table.to_string(index=False))
    print(f"  우리 경계 중 국립공원 밖 면적: {outside:.2f} km² (서울 도시자연공원구역 등)")

    OUTPUTS.mkdir(exist_ok=True)                                      # STEP 4
    save_and_check(table, OUTPUTS / "검증6_북한산_경계.csv")
    set_korean_font()
    fig, ax = plt.subplots(figsize=(8, 9))
    park[park["side"] == "도봉산 쪽"].plot(ax=ax, color="#d9d9d9", edgecolor="white", linewidth=0.3)
    park[park["side"] == "북한산 쪽"].plot(ax=ax, color="#a6cee3", edgecolor="white", linewidth=0.3)
    gpd.GeoSeries([ours], crs=5179).boundary.plot(ax=ax, color="#d62728", linewidth=1.2)
    ax.set_title("빨간 선 = 우리 북한산 경계(v2)\n파랑 = 국립공원 북한산 쪽, 회색 = 국립공원 도봉산·사패산 쪽")
    ax.set_axis_off()
    plt.tight_layout()
    plt.savefig(OUTPUTS / "검증6_북한산_경계.png", dpi=130)
    plt.close()
    print("  [그림] outputs/검증6_북한산_경계.png")
    return table


if __name__ == "__main__":
    validate()
