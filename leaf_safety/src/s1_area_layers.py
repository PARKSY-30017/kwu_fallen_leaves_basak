"""
================================================================
s1_area_layers.py  |  [1단계 · v3] 산 경계 안 임상도 조각 · 등산로 만들기 (서울 + 경기)
================================================================
[목적]       산 경계(mountain_boundary.gpkg, 서울+경기 21개 산) 안에 들어가는
               ① 1:5,000 임상도 조각  → 침엽수림 표시, 임상지수(FMI), 낙엽활엽수림 비율
               ② 등산로 선            → 지도 표시, 등산로 경사(미끄러움)
             를 잘라 내서 저장한다.
[입력]       data/master/mountain_boundary.gpkg       (산 경계)
             data/raw/forest/**/*.shp                 (산림빅데이터거래소 '임상도(1:5,000)_시군구', 서울·경기 시군구 파일 전부)
             data/raw/trails/**/*.shp 또는 *.geojson  (산림빅데이터거래소 '등산로_전국')
[출력]       data/master/forest_pieces_v3.gpkg   mountain_id | mountain_name | FRTP_CD | FRTP_NM | KOFTR_NM | forest_type | area_m2
             data/master/forest_ratio_v3.csv     산별 침엽수림·활엽수림·혼효림·낙엽활엽수림 비율
             data/master/trails_v3.geojson       mountain_id | mountain_name | MNTN_NM(산·봉우리) | PMNTN_NM(구간 이름) | PMNTN_DFFL(난이도)
                                                 | PMNTN_MTRQ(노면) | PMNTN_UPPL·GODN(오르막·내리막 분) | PMNTN_RISK(위험 요소) | clipped_length_m
[실행]       python src/s1_area_layers.py            (임상도 + 등산로, 몇 분 걸림)
             python src/s1_area_layers.py --trails   (등산로만)   /   --forest (임상도만)
[원본이 경기 쪽만 있으면] 서울 쪽은 v1(서울) 조각·등산로로 채운다. (겹치는 부분은 원본 우선)
[원본이 없으면] 그 부분만 건너뛴다. (임상도가 없으면 v1 서울 조각, 등산로가 없으면 v1 서울 등산로를 앱이 계속 씀)

[임상도 속성]  FRTP_CD 임상 코드: 1 침엽수림, 2 활엽수림, 3 혼효림, 4 죽림, 0 무립목지 등
               KOFTR_NM 수종 이름 (낙엽활엽수 여부를 고를 때 사용)
[전체 흐름]
  STEP 1. 산 경계 읽기 (EPSG:5179, 미터 단위)
  STEP 2. 임상도 shp 전부 읽어 합치기 → 산 경계로 자르기(overlay) → 면적 → 비율
  STEP 3. 등산로 읽어 합치기 → 산 경계로 자르기 → 길이
  STEP 4. 등산로 중 활엽수림을 지나는 부분 → trails_broadleaf_v3.geojson
"""
import pandas as pd
import geopandas as gpd
from config import (BOUNDARY_FILE, FOREST_RAW_DIR, TRAILS_RAW_DIR, FOREST_PIECES_FILE, FOREST_RATIO_FILE,
                    TRAILS_RESULT_FILE, SEOUL_PIECES_V1, SEOUL_TRAILS_V1, TRAILS_BROADLEAF_FILE, ENCODING)
from utils import save_and_check

CRS = 5179
FOREST_TYPE = {"1": "conifer", "2": "broad", "3": "mixed", "4": "other"}   # 4 죽림 = 기타 숲, 0 무립목지/비산림 = 숲 아님
# 낙엽활엽수가 아닌 활엽수 (상록활엽수 등) → 낙엽활엽수림 비율에서 뺀다
EVERGREEN_BROAD = ["상록활엽수", "가시나무", "동백나무", "후박나무", "녹나무", "구실잣밤나무", "붉가시나무"]


def read_all(folder, patterns):
    """폴더 안 공간 파일을 전부 읽어서 하나로 합친다 (시군구별로 나뉜 파일 대응). 없으면 None."""
    files = [p for pat in patterns for p in sorted(folder.glob(f"**/{pat}"))] if folder.exists() else []
    if not files:
        return None
    parts = []
    for p in files:
        g = read_one(p)
        if g.crs is None:
            print(f"    ⚠ {p.name}: 좌표계 정보(.prj)가 없어 EPSG:5186 으로 가정")
            g = g.set_crs(5186)
        parts.append(g.to_crs(CRS))
        print(f"    읽음: {p.name} ({len(g)}개)")
    return pd.concat(parts, ignore_index=True)


def read_one(p):
    """
    공간 파일 하나 읽기. 한글이 깨지는 경우를 차례로 시도한다.
      ① 그대로(UTF-8)  ② cp949(EUC-KR)  ③ 열 이름이 잘려서 깨진 파일(예: 10글자 제한에 한글 열 이름이 잘림)
         → latin1 로 일단 읽고 글자 열만 UTF-8 / cp949 로 다시 풀기
    """
    for enc in (None, "cp949"):
        try:
            return gpd.read_file(p) if enc is None else gpd.read_file(p, encoding=enc)
        except Exception:
            pass
    g = gpd.read_file(p, encoding="latin1")
    g.columns = [c.encode("latin1").decode("utf-8", "replace") if isinstance(c, str) else c for c in g.columns]
    for col in g.columns:
        if g[col].dtype == object and col != "geometry":
            raw = g[col].map(lambda v: v.encode("latin1") if isinstance(v, str) else v)
            try:
                g[col] = raw.map(lambda b: b.decode("utf-8") if isinstance(b, bytes) else b)
            except UnicodeDecodeError:
                g[col] = raw.map(lambda b: b.decode("cp949", "replace") if isinstance(b, bytes) else b)
    print(f"    ⚠ {p.name}: 열 이름이 깨져 있어 우회해서 읽음 (깨진 열은 쓰지 않음)")
    return g


def add_seoul_v1(raw, v1, cols):
    """
    원본이 경기 쪽만 있을 때, 서울 쪽은 v1(서울) 결과로 채운다.
    원본과 겹치는 v1 부분은 빼서 같은 숲·길이 두 번 세어지지 않게 한다.
    """
    v1 = v1.to_crs(CRS)
    for c in cols:
        if c not in v1.columns:
            v1[c] = ""
    covered = raw.buffer(3).union_all()                 # 원본이 이미 있는 곳 (3m 여유)
    v1 = v1[cols + ["geometry"]].copy()
    v1["geometry"] = v1.geometry.difference(covered)
    v1 = v1[~v1.geometry.is_empty & v1.geometry.notna()]
    print(f"    + 서울 v1 에서 {len(v1)}개 더함 (원본과 겹치는 부분은 뺌)")
    return pd.concat([raw[cols + ["geometry"]], v1], ignore_index=True)


def pick(df, *names):
    """여러 후보 이름 중 표에 있는 열 하나를 고른다 (자료 판마다 열 이름이 조금씩 달라서)."""
    for n in names:
        if n in df.columns:
            return n
    return None


def build_forest(bound):
    """STEP 2. 임상도 → 산 경계 안 조각 + 산별 비율."""
    raw = read_all(FOREST_RAW_DIR, ["*.shp"])
    if raw is None:
        print(f"  - 임상도 원본 없음 ({FOREST_RAW_DIR}) → 건너뜀 (v1 서울 조각 사용)")
        return None
    cd, nm, sp = pick(raw, "FRTP_CD"), pick(raw, "FRTP_NM"), pick(raw, "KOFTR_NM", "KOFTR_GROU_NM")
    if cd is None:
        raise SystemExit("임상도에 FRTP_CD(임상 코드) 열이 없습니다. 1:5,000 임상도가 맞는지 확인하세요.")
    raw = raw[[c for c in [cd, nm, sp] if c] + ["geometry"]].rename(columns={cd: "FRTP_CD", nm: "FRTP_NM", sp: "KOFTR_NM"})
    raw["geometry"] = raw.buffer(0)                                   # 꼬인 도형 바로잡기
    if SEOUL_PIECES_V1.exists():                                   # 서울 쪽은 v1 조각으로 채움
        raw = add_seoul_v1(raw, gpd.read_file(SEOUL_PIECES_V1), ["FRTP_CD", "FRTP_NM", "KOFTR_NM"])
    pieces = gpd.overlay(raw, bound, how="intersection", keep_geom_type=True)
    pieces["FRTP_CD"] = pieces["FRTP_CD"].astype(str).str.strip()
    pieces["forest_type"] = pieces["FRTP_CD"].map(FOREST_TYPE).fillna("nonforest")
    sp_name = pieces.get("KOFTR_NM", pd.Series("", index=pieces.index)).fillna("").astype(str)
    pieces["is_deciduous_broadleaf"] = (pieces["forest_type"] == "broad") & ~sp_name.str.contains("|".join(EVERGREEN_BROAD))
    pieces["area_m2"] = pieces.area
    pieces.to_file(FOREST_PIECES_FILE, driver="GPKG")
    print(f"  [저장] {FOREST_PIECES_FILE.name} (조각 {len(pieces)}개)")

    # 산별 비율: 숲 면적 = 침엽수 + 활엽수 + 혼효림 (+ 죽림 등 기타 숲)
    area = pieces[pieces["forest_type"] != "nonforest"].pivot_table(index=["mountain_id", "mountain_name"], columns="forest_type",
                              values="area_m2", aggfunc="sum", fill_value=0)
    for col in ["conifer", "broad", "mixed", "other"]:
        if col not in area.columns:
            area[col] = 0.0
    dec = pieces[pieces["is_deciduous_broadleaf"]].groupby("mountain_id")["area_m2"].sum()
    ratio = area.reset_index()
    ratio["forest_area_m2"] = ratio[["conifer", "broad", "mixed", "other"]].sum(axis=1)
    for col in ["conifer", "broad", "mixed"]:
        ratio[f"{col}_ratio"] = ratio[col] / ratio["forest_area_m2"]
    ratio["deciduous_area_m2"] = ratio["mountain_id"].map(dec).fillna(0)
    ratio["deciduous_ratio"] = ratio["deciduous_area_m2"] / ratio["forest_area_m2"]
    ratio["mixed_area_m2"] = ratio["mixed"]
    cols = ["mountain_id", "mountain_name", "forest_area_m2", "deciduous_area_m2", "deciduous_ratio",
            "mixed_area_m2", "conifer_ratio", "broad_ratio", "mixed_ratio"]
    return save_and_check(ratio[cols].round(4), FOREST_RATIO_FILE)


TRAIL_COLS = ["MNTN_NM", "PMNTN_NM", "PMNTN_DFFL", "PMNTN_MTRQ", "PMNTN_UPPL", "PMNTN_GODN", "PMNTN_RISK", "PMNTN_MAIN"]
TRAIL_MARGIN_M = 30      # 경계 바깥으로 이만큼은 등산로를 살린다 (경계선 근처에서 끊기지 않게)


def fill_holes(geom):
    """도형 안쪽 구멍을 메운다 (바깥 테두리만 남김)."""
    from shapely.geometry import Polygon, MultiPolygon
    if geom.geom_type == "Polygon":
        return Polygon(geom.exterior)
    if geom.geom_type == "MultiPolygon":
        return MultiPolygon([Polygon(p.exterior) for p in geom.geoms])
    return geom


def build_trails(bound):
    """STEP 3. 등산로 → 산 경계 안 선 + 길이."""
    raw = read_all(TRAILS_RAW_DIR, ["*.shp", "*.geojson"])
    if raw is None:
        print(f"  - 등산로 원본 없음 ({TRAILS_RAW_DIR}) → 건너뜀 (v1 서울 등산로 사용)")
        return None
    raw = raw[raw.geometry.type.isin(["LineString", "MultiLineString"])]
    # 등산로 속성 (산림청 등산로 테이블정의서): 산·봉우리 이름, 구간 이름, 난이도, 노면,
    #   오르막·내리막 시간(분), 위험 요소, 주요 지점
    keep = {pick(raw, "MNTN_NM"): "MNTN_NM", pick(raw, "PMNTN_NM"): "PMNTN_NM", pick(raw, "PMNTN_DFFL"): "PMNTN_DFFL",
            pick(raw, "PMNTN_MTRQ"): "PMNTN_MTRQ", pick(raw, "PMNTN_UPPL"): "PMNTN_UPPL",
            pick(raw, "PMNTN_GODN"): "PMNTN_GODN", pick(raw, "PMNTN_RISK"): "PMNTN_RISK", pick(raw, "PMNTN_MAIN"): "PMNTN_MAIN"}
    keep = {k: v for k, v in keep.items() if k}
    raw = raw[list(keep) + ["geometry"]].rename(columns=keep)
    for col in TRAIL_COLS:
        if col not in raw.columns:
            raw[col] = ""
    # 전국 자료라 크다 → 산 경계 사각형 안만 먼저 고른 뒤 자르기
    raw = raw.cx[slice(*bound.total_bounds[[0, 2]]), slice(*bound.total_bounds[[1, 3]])]
    if SEOUL_TRAILS_V1.exists():                                       # 서울 쪽은 v1 등산로로 채움
        raw = add_seoul_v1(raw, gpd.read_file(SEOUL_TRAILS_V1), TRAIL_COLS)
    # 산 경계 안의 구멍(사찰·마을·시설 등 경계 밖으로 빠진 땅)에서 등산로가 끊기지 않도록
    # 구멍을 메우고 바깥으로 30m 여유를 준 경계로 자른다
    filled = bound.copy()
    filled["geometry"] = filled.geometry.apply(fill_holes).buffer(TRAIL_MARGIN_M)
    trails = gpd.overlay(raw, filled, how="intersection", keep_geom_type=True)
    trails["clipped_length_m"] = trails.length.round(1)
    trails = trails[trails["clipped_length_m"] > 1]
    trails.to_crs(4326).to_file(TRAILS_RESULT_FILE, driver="GeoJSON")
    print(f"  [저장] {TRAILS_RESULT_FILE.name} (선 {len(trails)}개)")
    print(trails.groupby("mountain_name")["clipped_length_m"].sum().div(1000).round(1).rename("등산로 km").to_string())
    return trails


def build_trail_leaf():
    """
    STEP 4. 등산로 중 활엽수림(임상 코드 2, 가을에 낙엽이 쌓이는 숲)을 지나는 부분만 잘라 낸다.
            → 앱에서 그 산의 미끄러움·산불 위험 단계에 따라 색을 칠한다.
    """
    pieces_path = FOREST_PIECES_FILE if FOREST_PIECES_FILE.exists() else SEOUL_PIECES_V1
    if not TRAILS_RESULT_FILE.exists() or not pieces_path.exists():
        print("  - 등산로·임상도 결과가 없어 활엽수림 구간을 건너뜀")
        return None
    trails = gpd.read_file(TRAILS_RESULT_FILE).to_crs(CRS)
    broad = gpd.read_file(pieces_path).to_crs(CRS)
    broad = broad[broad["FRTP_CD"].astype(str).str.strip() == "2"]
    broad = broad.dissolve(by="mountain_id").reset_index()[["mountain_id", "geometry"]].rename(columns={"mountain_id": "mid_b"})
    parts = gpd.overlay(trails[["mountain_id", "mountain_name", "PMNTN_NM", "geometry"]], broad, how="intersection", keep_geom_type=True)
    parts = parts[parts["mountain_id"] == parts["mid_b"]].drop(columns="mid_b")      # 같은 산의 활엽수림만
    parts["leaf_length_m"] = parts.length.round(1)
    parts = parts[parts["leaf_length_m"] > 1]
    parts.to_crs(4326).to_file(TRAILS_BROADLEAF_FILE, driver="GeoJSON")
    share = (parts.groupby("mountain_name")["leaf_length_m"].sum() / trails.assign(L=trails.length).groupby("mountain_name")["L"].sum() * 100).round(0)
    print(f"  [저장] {TRAILS_BROADLEAF_FILE.name} (선 {len(parts)}개) · 산별 등산로 중 활엽수림 비율(%):")
    print(share.dropna().astype(int).to_string())
    return parts


if __name__ == "__main__":
    print("[1단계 · v3] 산 경계 안 임상도 · 등산로")
    bound = gpd.read_file(BOUNDARY_FILE).to_crs(CRS)                  # STEP 1
    bound = bound.dissolve(by=["mountain_id", "mountain_name"]).reset_index()[["mountain_id", "mountain_name", "geometry"]]
    import sys
    if "--trails" not in sys.argv:                                    # python src/s1_area_layers.py --trails → 등산로만 다시
        build_forest(bound)                                           # STEP 2
    if "--forest" not in sys.argv:                                    # python src/s1_area_layers.py --forest → 임상도만 다시
        build_trails(bound)                                           # STEP 3
    build_trail_leaf()                                                # STEP 4
