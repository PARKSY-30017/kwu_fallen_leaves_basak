"""
================================================================
s1_boundary.py  |  [1단계 · v2 전처리 팀용] 산 경계 만들기 (서울 + 경기)
================================================================
[대상]       config.MOUNTAINS 의 21개 산 전부. 경기도 쪽 추가는 gyeonggi_km > 0 인 7곳만
             (북한산·수락산·불암산·관악산·청계산·인능산·봉산)
[목적]       ① 서울 쪽은 v1 에서 쓴 "산 이름이 붙은" 공원구역을 그대로 쓰고,
             ② 경기도 쪽 공원구역·국립공원을 "가장 가까운 정상" 기준으로 나눠서 더한다.
             → 21개 산의 최종 경계(서울 + 경기)를 만든다.
[입력]       config.SEOUL_NAMED_ZONE      서울 공원구역 (mountain_id 있음)
             config.EXTRA_BOUNDARY_FILES  국립공원 경계, 전국 도시자연공원구역 (있는 것만)
[출력]       data/master/mountain_boundary_auto.gpkg
             열: mountain_id | mountain_name | boundary_source | area_km2 | geometry
             outputs/check_boundary.png   ← 눈으로 확인하는 지도
[실행]       python src/s1_boundary.py
             경기도 쪽이 너무 넓게(또는 좁게) 잡히면 config.py 의 gyeonggi_km 를 조절해서 다시 실행
[참고]       좌표계가 파일마다 다르다 → 반드시 to_crs(5179)로 맞춘 다음 계산한다.

[왜 서울 쪽은 이름으로, 경기도 쪽은 거리로?]
  서울 파일에는 조각마다 산 이름이 있어서 그대로 쓰면 정확하다.
  경기도·국립공원 파일에는 산 이름이 없어서, 조각에서 가장 가까운 정상을 그 산으로 본다.
  이때 도봉산·사패산 정상도 같이 넣어 두면, 그쪽에 가까운 조각은 도봉산으로 빠진다.

[새로 쓰는 도구: geopandas 한 줄 요약]
  gpd.read_file()     지도 파일 읽기    (= pd.read_csv)
  .to_crs(5179)       좌표계 바꾸기     (미터 단위로)
  .explode()          묶인 도형을 조각 하나 = 한 줄로 풀기
  .difference(x)      x 와 겹치는 부분 빼기
  voronoi_polygons()  점마다 '그 점이 가장 가까운 영역' 만들기
  gpd.overlay()       두 지도의 겹치는 부분 구하기 (교집합)
  .dissolve(by=...)   같은 산 조각끼리 하나로 합치기 (= 도형 버전 groupby)

[전체 흐름]
  STEP 1. 서울 기준 경계 읽기 (21개 산)
  STEP 2. 추가 경계 파일 읽기 → 서울 기준과 겹치는 부분 빼기 (중복 방지)
  STEP 3. 산마다 기준점(대표 지점 또는 지정한 정상)을 찍고,
          "그 기준점이 가장 가까운 영역"으로 추가 경계를 자르기
  STEP 4. 비대상 산(도봉산 등) 영역 버리기 + 기준점에서 gyeonggi_km 밖 잘라내기
          (gyeonggi_km = 0 인 산은 추가 조각을 받지 않음)
  STEP 6. 서울 + 추가를 산별로 합쳐서 저장 + 확인 지도
"""
import pandas as pd
import geopandas as gpd
import matplotlib.pyplot as plt
from shapely.geometry import Point
from config import (SEOUL_NAMED_ZONE, SEOUL_FALLBACK, EXTRA_BOUNDARY_FILES, MOUNTAINS,
                    SUMMIT_OVERRIDE, SPLIT_ONLY, MASTER, OUTPUTS)
from utils import set_korean_font, mountain_points

CRS_LATLON, CRS_METER = 4326, 5179
TARGET_IDS = list(MOUNTAINS.keys())


# ── STEP 1 ────────────────────────────────────────────────
def load_seoul_base():
    """서울 쪽 경계(산 이름 있음)를 읽어서 config 에 있는 산만 남긴다."""
    path = SEOUL_NAMED_ZONE if SEOUL_NAMED_ZONE.exists() else SEOUL_FALLBACK
    print(f"  - 서울 기준 경계: {path.name}")
    seoul = gpd.read_file(path).to_crs(CRS_METER)
    seoul = seoul[seoul["mountain_id"].isin(TARGET_IDS)]
    seoul = seoul.dissolve(by="mountain_id").reset_index()[["mountain_id", "geometry"]]
    seoul["boundary_source"] = "서울_도시자연공원구역"
    return seoul


# ── STEP 2 ────────────────────────────────────────────────
def load_extra(seoul):
    """추가 경계 파일을 읽고, 서울 기준과 겹치는 부분은 뺀다."""
    parts = []
    for path, source in EXTRA_BOUNDARY_FILES:
        if not path.exists():
            print(f"  - 없음(건너뜀): {path.name}")
            continue
        gdf = gpd.read_file(path).to_crs(CRS_METER)[["geometry"]]
        gdf["boundary_source"] = source
        parts.append(gdf)
        print(f"  - 읽음: {path.name} ({len(gdf)}개 도형)")
    if not parts:
        return None

    extra = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=CRS_METER)
    seoul_all = seoul.union_all()                       # 서울 기준 경계 전체를 한 덩어리로
    extra["geometry"] = extra.difference(seoul_all)     # 이미 있는 부분 빼기 (두 번 세지 않게)
    extra = extra[~extra.is_empty].explode(index_parts=False).reset_index(drop=True)
    return extra


def seed_points(seoul_path):
    """
    경계를 나눌 기준점 표를 만든다.
      · 21개 산: 서울 공원구역의 대표 지점 (SUMMIT_OVERRIDE 에 있으면 그 정상 좌표)
      · 비대상 산: 도봉산·사패산 정상 (북한산국립공원에서 도봉산 쪽을 떼어내는 용도)
    """
    pts = mountain_points(seoul_path, SUMMIT_OVERRIDE)
    pts = pts[pts["mountain_id"].isin(TARGET_IDS)][["mountain_id", "lat", "lon"]]
    extra = pd.DataFrame([{"mountain_id": k, "lat": v["summit"][0], "lon": v["summit"][1]}
                          for k, v in SPLIT_ONLY.items()])
    pts = pd.concat([pts, extra], ignore_index=True)
    geom = [Point(lon, lat) for lat, lon in zip(pts["lat"], pts["lon"])]   # ⚠ Point(경도, 위도)
    return gpd.GeoDataFrame(pts[["mountain_id"]], geometry=geom, crs=CRS_LATLON).to_crs(CRS_METER)


def voronoi_cells(peaks):
    """
    정상마다 "그 정상이 가장 가까운 영역"(보로노이 영역)을 만든다.
    예) 북한산 영역 = 지도 위에서 북한산 정상이 다른 정상들보다 가까운 모든 곳
    국립공원 경계처럼 커다란 도형 하나도 이 영역으로 잘라서 산별로 나눌 수 있다.
    """
    from shapely import voronoi_polygons, MultiPoint
    pts = MultiPoint(list(peaks.geometry))
    cells = gpd.GeoDataFrame(geometry=list(voronoi_polygons(pts, extend_to=pts.buffer(50000)).geoms),
                             crs=CRS_METER)
    # 각 영역에 어느 정상이 들어 있는지 붙이기 (sjoin = 공간 기준 merge)
    cells = gpd.sjoin(cells, peaks, predicate="contains").drop(columns="index_right")
    return cells[["mountain_id", "geometry"]]


def assign_extra(extra, peaks):
    # ── STEP 3. 기준점별 영역으로 자르기 ────────────────────
    #   overlay(intersection): 추가 경계 ∩ 기준점별 영역 → 조각마다 산 ID 가 붙는다
    cells = voronoi_cells(peaks)
    assigned = gpd.overlay(extra, cells, how="intersection")

    # ── STEP 4. 걸러내기 ───────────────────────────────────
    assigned = assigned[assigned["mountain_id"].isin(TARGET_IDS)]      # 도봉산·사패산 영역 버림
    keep = []
    for mid, group in assigned.groupby("mountain_id"):
        km = MOUNTAINS[mid]["gyeonggi_km"]
        if km <= 0:                                  # 서울 안에만 있는 산 → 추가하지 않음
            continue
        center = peaks.loc[peaks["mountain_id"] == mid, "geometry"].iloc[0]
        group = group.copy()
        group["geometry"] = group.intersection(center.buffer(km * 1000))   # 반경 km 원 안쪽만
        keep.append(group[~group.is_empty])
        print(f"  - {MOUNTAINS[mid]['name']}: 기준점 반경 {km}km 안의 추가 경계 반영")
    if not keep:
        return None
    assigned = gpd.GeoDataFrame(pd.concat(keep, ignore_index=True), crs=CRS_METER)
    return assigned[["mountain_id", "boundary_source", "geometry"]]


def build_boundary():
    print("[STEP 1] 서울 기준 경계 읽기")
    seoul_path = SEOUL_NAMED_ZONE if SEOUL_NAMED_ZONE.exists() else SEOUL_FALLBACK
    seoul = load_seoul_base()

    print("[STEP 2] 추가 경계(경기도·국립공원) 읽기")
    extra = load_extra(seoul)

    if extra is None:
        print("  ⚠ 추가 경계 파일이 없어 서울 구역만으로 저장합니다.")
        combined = seoul
    else:
        print("[STEP 3~4] 추가 경계를 가장 가까운 산 기준으로 나누기")
        peaks = seed_points(seoul_path)
        added = assign_extra(extra, peaks)
        combined = seoul if added is None else gpd.GeoDataFrame(
            pd.concat([seoul, added], ignore_index=True), crs=CRS_METER)

    print("[STEP 6] 산별로 합쳐서 저장")
    result = combined.dissolve(
        by="mountain_id",
        aggfunc={"boundary_source": lambda s: "+".join(sorted(set(s)))},
    ).reset_index()
    result["mountain_name"] = result["mountain_id"].map(lambda m: MOUNTAINS[m]["name"])
    result["area_km2"] = (result.area / 1e6).round(3)
    result = result[["mountain_id", "mountain_name", "boundary_source", "area_km2", "geometry"]]

    MASTER.mkdir(parents=True, exist_ok=True)
    result.to_file(MASTER / "mountain_boundary_auto.gpkg", driver="GPKG")
    print(f"  [저장] mountain_boundary_auto.gpkg")
    draw_check_map(result, seoul_path)
    return result


def draw_check_map(result, seoul_path):
    """결과를 지도로 그려 outputs/check_boundary.png 로 저장 (눈으로 확인용)."""
    set_korean_font()
    OUTPUTS.mkdir(exist_ok=True)
    ax = result.plot(column="mountain_name", figsize=(10, 10), alpha=0.7, cmap="tab20")
    peaks = seed_points(seoul_path)
    peaks.plot(ax=ax, color="black", marker="^", markersize=25)
    names = {**{k: v["name"] for k, v in MOUNTAINS.items()}, **{k: v["name"] for k, v in SPLIT_ONLY.items()}}
    for _, p in peaks.iterrows():
        ax.annotate(names[p["mountain_id"]], (p.geometry.x, p.geometry.y),
                    xytext=(4, 4), textcoords="offset points", fontsize=8)
    ax.set_title("산 경계 확인 (▲ = 기준점, 색 = 산)")
    ax.set_axis_off()
    plt.savefig(OUTPUTS / "check_boundary.png", dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  [그림] outputs/check_boundary.png  ← 꼭 열어서 확인")


if __name__ == "__main__":
    out = build_boundary()
    print(out[["mountain_id", "mountain_name", "boundary_source", "area_km2"]])
