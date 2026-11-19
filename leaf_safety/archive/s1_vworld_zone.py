"""
================================================================
s1_vworld_zone.py  |  [1단계 · v2 준비] 브이월드 도시자연공원구역 받기 + 기존 산 경계와 비교
================================================================
[목적]       지금 산 경계는 "서울시 도시자연공원구역"이라 경기도 쪽(수락산·불암산·관악산·청계산·
             인능산·봉산 등)이 잘려 있다. 브이월드 API 로 서울·경기 도시자연공원구역을 받아서
             ① 원본 GeoJSON 으로 저장하고
             ② 산마다 "기존 경계와 겹치는 구역"을 모아 새 경계 후보를 만들고
             ③ 기존 경계와 면적을 비교해 표·그림으로 남긴다.
[입력]       keys/vworld_key.txt               (브이월드 인증키, ⚠ 업로드 금지)
             data/master/forest_pieces_v1_seoul.gpkg   (기존 산 경계 = 서울 임상도 조각)
[출력]       data/raw/boundary/vworld_urban_park_zone.geojson   받은 원본 (EPSG:4326)
             data/master/mountain_zone_vworld.gpkg               산별 새 경계 후보 (EPSG:5179)
             outputs/산경계_비교_vworld.csv                        산별 면적 비교
             outputs/산경계_비교_vworld.png                        산별 지도 (회색=새 후보, 초록=기존)
[실행]       python src/s1_vworld_zone.py            ← 받기 + 비교
             python src/s1_vworld_zone.py --compare  ← 이미 받은 원본으로 비교만 다시

[브이월드 데이터 API 한 줄 요약]
  https://api.vworld.kr/req/data?service=data&request=GetFeature&data=LT_C_UQ162
      &geomFilter=BOX(서,남,동,북)&size=1000&page=1&format=json&geometry=true&crs=EPSG:4326&key=…
  → response.result.featureCollection 이 그대로 GeoJSON (도형 + 속성)
  · 한 번에 최대 1,000개 → 넘으면 page 를 올려 가며 다시 요청
  · 넓은 범위를 한 번에 물으면 거절될 수 있어 VWORLD_TILE_DEG(약 5km) 칸으로 나눠 묻는다
  · 칸 경계에 걸친 구역은 여러 칸에서 똑같이 나오므로 마지막에 중복 제거 (id 기준)
  · 속성: uname(도시자연공원구역) dnum(구역 번호) dyear(연도) sido_name(시도) sigg_name(시군구)
    ⚠ 산 이름은 없다 → 기존 산 경계와 겹치는지로 어느 산 구역인지 정한다

[전체 흐름]
  STEP 1. 조회 범위를 작은 칸으로 나누기
  STEP 2. 칸마다 요청 (페이지 넘기기) → 도형 모으기
  STEP 3. 중복 제거 → 원본 GeoJSON 저장
  STEP 4. 기존 산 경계와 겹치는 구역 → 산별 새 경계 후보
  STEP 5. 면적 비교 표 + 지도 그림
"""
import json
import sys
import time
import pandas as pd
import requests
from config import (VWORLD_KEY_FILE, VWORLD_URL, VWORLD_LAYER, VWORLD_DOMAIN, VWORLD_BBOX,
                    VWORLD_TILE_DEG, VWORLD_ZONE_FILE, FOREST_PIECES_FILE, MASTER, OUTPUTS)
from utils import read_key, save_and_check, set_korean_font

MIN_OVERLAP_M2 = 5_000     # 기존 경계와 이만큼(0.5ha) 이상 겹쳐야 그 산의 구역으로 본다 (경계선만 닿는 이웃 구역 제외)


# ════════════════════════════════════════════════════════════
# STEP 1~3. 받기
# ════════════════════════════════════════════════════════════
def tiles(bbox, step):
    """STEP 1. (서, 남, 동, 북) 사각형을 step 도 간격의 작은 칸 목록으로 나눈다."""
    w, s, e, n = bbox
    out = []
    y = s
    while y < n:
        x = w
        while x < e:
            out.append((round(x, 4), round(y, 4), round(min(x + step, e), 4), round(min(y + step, n), 4)))
            x += step
        y += step
    return out


def request_page(key, box, page):
    """STEP 2. 칸 하나의 page 번째 결과. (도형 목록, 전체 페이지 수) 를 돌려준다."""
    params = {"service": "data", "version": "2.0", "request": "GetFeature", "data": VWORLD_LAYER, "key": key,
              "columns": "uname,dnum,dyear,sido_name,sigg_name,ag_geom",   # 구역 이름·번호·연도·시도·시군구·도형
              "geomFilter": "BOX({},{},{},{})".format(*box), "size": 1000, "page": page,
              "format": "json", "geometry": "true", "attribute": "true", "crs": "EPSG:4326"}
    if VWORLD_DOMAIN:
        params["domain"] = VWORLD_DOMAIN
    res = requests.get(VWORLD_URL, params=params, timeout=30)
    body = res.json()["response"]
    status = body.get("status")
    if status == "NOT_FOUND":                       # 이 칸에는 구역 없음 (정상)
        return [], 0
    if status != "OK":                              # 키 오류, 도메인 불일치 등
        err = body.get("error", {})
        raise RuntimeError(f"브이월드 오류: {err.get('code')} {err.get('text')}")
    feats = body["result"]["featureCollection"]["features"]
    return feats, int(body["page"]["total"])


def download(key):
    all_feats = []
    boxes = tiles(VWORLD_BBOX, VWORLD_TILE_DEG)
    print(f"  조회 칸 {len(boxes)}개")
    for i, box in enumerate(boxes, 1):
        page, total = 1, 1
        while page <= total:                        # 1,000개가 넘으면 다음 페이지
            feats, total = request_page(key, box, page)
            all_feats += feats
            page += 1
            time.sleep(0.2)                         # 서버에 부담 주지 않게 잠깐 쉼
        if i % 10 == 0:
            print(f"    {i}/{len(boxes)}칸 완료, 지금까지 도형 {len(all_feats)}개 (중복 포함)")

    # STEP 3. 중복 제거: 같은 구역은 속성과 도형이 완전히 같다
    unique = {}
    for f in all_feats:
        sig = f.get("id") or json.dumps(f["properties"], sort_keys=True, ensure_ascii=False)
        unique[sig] = f
    feats = list(unique.values())
    print(f"  중복 제거 후 구역 {len(feats)}개")

    VWORLD_ZONE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(VWORLD_ZONE_FILE, "w", encoding="utf-8") as fp:
        json.dump({"type": "FeatureCollection", "features": feats}, fp, ensure_ascii=False)
    print(f"  [저장] {VWORLD_ZONE_FILE.name}")
    if feats:
        print(f"  속성 예시: {feats[0]['properties']}")


# ════════════════════════════════════════════════════════════
# STEP 4~5. 기존 경계와 비교
# ════════════════════════════════════════════════════════════
def compare():
    import geopandas as gpd
    import matplotlib.pyplot as plt

    zones = gpd.read_file(VWORLD_ZONE_FILE).to_crs(5179)
    zones["geometry"] = zones.buffer(0)                                  # 꼬인 도형 바로잡기
    zones["zone_no"] = range(len(zones))
    old = gpd.read_file(FOREST_PIECES_FILE).to_crs(5179)
    old = old.dissolve(by=["mountain_id", "mountain_name"]).reset_index()[["mountain_id", "mountain_name", "geometry"]]

    # STEP 4. 산마다 기존 경계와 충분히 겹치는 구역을 모은다
    hits = gpd.overlay(old, zones[["zone_no", "geometry"]], how="intersection", keep_geom_type=True)
    hits["overlap_m2"] = hits.area
    hits = hits[hits["overlap_m2"] >= MIN_OVERLAP_M2]
    shared = hits.groupby("zone_no")["mountain_id"].nunique()             # 한 구역이 여러 산에 걸치는지

    rows, new_shapes = [], []
    for _, m in old.iterrows():
        nos = hits.loc[hits["mountain_id"] == m["mountain_id"], "zone_no"].unique()
        if len(nos) == 0:
            rows.append({"mountain_id": m["mountain_id"], "mountain_name": m["mountain_name"],
                         "old_area_ha": round(m.geometry.area / 1e4, 1), "zones": 0})
            continue
        new = zones[zones["zone_no"].isin(nos)].union_all()
        inter = new.intersection(m.geometry).area
        rows.append({
            "mountain_id": m["mountain_id"], "mountain_name": m["mountain_name"],
            "old_area_ha": round(m.geometry.area / 1e4, 1),               # 기존(서울 임상도 조각) 면적
            "new_area_ha": round(new.area / 1e4, 1),                       # 새 후보(구역 전체) 면적
            "old_covered_pct": round(inter / m.geometry.area * 100, 1),    # 기존 경계가 새 후보 안에 들어가는 비율
            "added_area_ha": round(new.difference(m.geometry).area / 1e4, 1),   # 새로 늘어나는 면적
            "zones": len(nos),
            "shared_with_other_mountain": int(sum(shared.get(z, 1) > 1 for z in nos)),
        })
        new_shapes.append({"mountain_id": m["mountain_id"], "mountain_name": m["mountain_name"], "geometry": new})

    table = pd.DataFrame(rows)
    OUTPUTS.mkdir(exist_ok=True)
    save_and_check(table, OUTPUTS / "산경계_비교_vworld.csv")
    print(table.to_string(index=False))
    if new_shapes:
        gpd.GeoDataFrame(new_shapes, crs=5179).to_file(MASTER / "mountain_zone_vworld.gpkg", driver="GPKG")
        print("  [저장] mountain_zone_vworld.gpkg (산별 새 경계 후보)")

    # STEP 5. 산별 작은 지도 21장
    set_korean_font()
    new_gdf = gpd.GeoDataFrame(new_shapes, crs=5179) if new_shapes else None
    fig, axes = plt.subplots(4, 6, figsize=(18, 12))
    for ax, (_, m) in zip(axes.flat, old.iterrows()):
        if new_gdf is not None and (new_gdf["mountain_id"] == m["mountain_id"]).any():
            new_gdf[new_gdf["mountain_id"] == m["mountain_id"]].plot(ax=ax, color="#bbbbbb")
        gpd.GeoSeries([m.geometry], crs=5179).plot(ax=ax, color="#2e8b57")
        ax.set_title(f"{m['mountain_id']} {m['mountain_name']}", fontsize=10)
        ax.set_axis_off()
    for ax in list(axes.flat)[len(old):]:
        ax.set_axis_off()
    fig.suptitle("회색 = 브이월드 도시자연공원구역(새 후보), 초록 = 기존 경계(서울 임상도 조각)")
    plt.tight_layout()
    plt.savefig(OUTPUTS / "산경계_비교_vworld.png", dpi=130)
    plt.close()
    print("  [그림] outputs/산경계_비교_vworld.png")


if __name__ == "__main__":
    print("[1단계 · v2 준비] 브이월드 도시자연공원구역")
    if "--compare" not in sys.argv:
        download(read_key(VWORLD_KEY_FILE))
    compare()
