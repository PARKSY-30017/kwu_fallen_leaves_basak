"""
================================================================
s2_fire_official.py  |  [2단계] 산불위험예보 수집 (하루 2회)
================================================================
[목적]       국립산림과학원 산불위험예보(시군구 단위)를 받아 산별로 기록한다.
             우리가 계산한 "화재 주의"와 비교하는 공식 기준값으로 쓴다.
[입력]       mountain_master.csv 의 fire_area (산이 속한 서울 자치구)  /  keys/fire_key.txt
             config.MOUNTAIN_GG_AREAS (경기까지 넓힌 7개 산의 경기 쪽 시군)
[출력]       data/log/fire_log.csv
             mountain_id | date | fire_area | fire_index | fire_grade            ← 서울 자치구 값
                         | fire_area_gg | fire_index_gg | fire_grade_gg            ← 경기 쪽 (여러 시군이면 최고값)
                         | fire_index_max | fire_grade_max | collected_at         ← 둘 중 높은 값
             data/log/fire_raw/YYYYMMDD_HHMM_서울.json, _경기.json   ← API 원본 응답
[실행]       python src/s2_fire_official.py               ← 실제 수집
             python src/s2_fire_official.py --if-missing  ← 오늘 값이 없을 때만 (예약 실행이 놓쳤을 때 대비)
[참고]       config.FIRE_OPERATIONS 의 기능 이름을 차례로 시도하고 처음 성공한 것을 쓴다.
             응답 필드: sigun(자치구 이름), meanavg(평균 위험지수), analdate(분석 시각)
             원본 응답은 fire_raw 폴더에 json 으로 저장한다.

[등급 기준] 산불위험지수 0~100 → 낮음(~50) / 다소높음(51~65) / 높음(66~85) / 매우높음(86~)
            (국립산림과학원 산불위험예보 등급 기준)

[전체 흐름]
  STEP 1. 시도(서울 11, 경기 41)마다 시군구별 예보 요청
  STEP 2. 원본 응답을 json 파일로 저장
  STEP 3. 산마다 서울 자치구 값 + 경기 쪽 시군 값 + 둘 중 최고값
  STEP 4. 로그에 이어 붙이기
"""
import json
from datetime import datetime
import numpy as np
import pandas as pd
import requests
from config import (MASTER, LOG, FIRE_KEY_FILE, FIRE_BASE, FIRE_OPERATIONS, FIRE_SIDO_CODE, SEOUL_GU_CODE,
                    FIRE_GG_SIDO_CODE, GYEONGGI_CODE, MOUNTAIN_GG_AREAS, ENCODING)
from utils import append_log, read_key, safe_err

LOG_PATH = LOG / "fire_log.csv"
RAW_DIR = LOG / "fire_raw"

# 응답에서 꺼낼 필드 이름
FIELD = {"area": "sigun", "index": "meanavg", "date": "analdate"}
GRADE_CUTS = [(86, "매우높음"), (66, "높음"), (51, "다소높음"), (0, "낮음")]


def to_grade(index):
    """산불위험지수 숫자 → 등급 글자."""
    if pd.isna(index):
        return np.nan
    for cut, name in GRADE_CUTS:          # 큰 기준부터 차례로 비교 (3주차 선택 구조)
        if index >= cut:
            return name


def request_sido(key, sido, codes, tag):
    """STEP 1~2. 시도 하나(서울 11 / 경기 41)의 시군구 예보를 요청하고 원본을 저장한다. 실패하면 []."""
    params = {"serviceKey": key, "pageNo": 1, "numOfRows": 100, "_type": "json",
              "localAreas": ",".join(codes), "upplocalcd": sido, "excludeForecast": 1}
    data, ok = None, False
    for op in FIRE_OPERATIONS:                    # 기능 이름 후보를 차례로 시도
        try:
            data = requests.get(f"{FIRE_BASE}/{op}", params=params, timeout=15).json()
        except Exception as e:
            print(f"  - [{tag}] {op}: 응답을 읽지 못함 ({safe_err(e)})")
            data = None
            continue
        err = data.get("OpenAPI_ServiceResponse", {}).get("cmmMsgHeader")   # 공공데이터포털 오류 형식
        if err:
            print(f"  - [{tag}] {op}: {err.get('returnAuthMsg')} ({err.get('errMsg')})")
            continue
        ok = True
        break

    RAW_DIR.mkdir(parents=True, exist_ok=True)   # 원본 저장 (성공·실패 모두 → 원인 확인용)
    with open(RAW_DIR / f"{datetime.now():%Y%m%d_%H%M}_{tag}.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    if not ok:
        print(f"  ⚠ [{tag}] 실패: 활용신청 승인 여부와 키를 확인하세요.")
        return []
    try:
        items = data["response"]["body"]["items"]["item"]
    except (KeyError, TypeError):
        print(f"  ⚠ [{tag}] 응답 구조가 예상과 다릅니다. fire_raw 폴더의 json 을 확인하세요.")
        return []
    items = [items] if isinstance(items, dict) else items     # 결과가 1개면 딕셔너리로 옴
    print(f"  - [{tag}] 시군구 {len(items)}개 받음: {[it.get(FIELD['area']) for it in items][:6]}")
    return items


def find_index(items, name):
    """
    이름으로 지수 찾기. '고양시 덕양구' 처럼 두 단어면 구(뒤) → 시(앞) 순서로 찾는다.
    응답이 '덕양구' / '고양시 덕양구' / '고양시' 어느 쪽이어도 찾을 수 있게 포함 여부로 비교.
    """
    for word in reversed(name.split()):
        for it in items:
            if word in str(it.get(FIELD["area"], "")).replace(" ", ""):
                return to_float(it.get(FIELD["index"]))
    return np.nan


def collect(key):
    master = pd.read_csv(MASTER / "mountain_master.csv", encoding=ENCODING)
    now = datetime.now()

    # STEP 1~2. 서울 자치구 + 경기 시군 각각 요청
    seoul_codes = sorted({SEOUL_GU_CODE[g] for g in master["fire_area"].dropna() if g in SEOUL_GU_CODE})
    gg_codes = sorted({c for codes in GYEONGGI_CODE.values() for c in codes})
    seoul = request_sido(key, FIRE_SIDO_CODE, seoul_codes, "서울")
    gg = request_sido(key, FIRE_GG_SIDO_CODE, gg_codes, "경기")
    if not seoul and not gg:
        return None

    # STEP 3. 산마다: 서울 자치구 값 + 경기 쪽 시군 값(여러 곳이면 가장 높은 값) + 둘 중 최고
    rows = []
    for _, m in master.iterrows():
        idx = find_index(seoul, m["fire_area"])
        gg_areas = MOUNTAIN_GG_AREAS.get(m["mountain_id"], [])
        gg_vals = [find_index(gg, a) for a in gg_areas]
        gg_vals = [v for v in gg_vals if pd.notna(v)]
        idx_gg = max(gg_vals) if gg_vals else np.nan
        idx_max = np.nanmax([idx, idx_gg]) if pd.notna(idx) or pd.notna(idx_gg) else np.nan
        rows.append({"mountain_id": m["mountain_id"], "date": now.strftime("%Y-%m-%d"),
                     "fire_area": m["fire_area"], "fire_index": idx, "fire_grade": to_grade(idx),
                     "fire_area_gg": ",".join(gg_areas), "fire_index_gg": idx_gg, "fire_grade_gg": to_grade(idx_gg),
                     "fire_index_max": idx_max, "fire_grade_max": to_grade(idx_max),
                     "collected_at": now.strftime("%Y-%m-%d %H:%M")})
    out = pd.DataFrame(rows)
    has_gg = out["fire_area_gg"] != ""
    print(f"  경기 쪽 값을 찾은 산: {out.loc[has_gg, 'fire_index_gg'].notna().sum()} / {has_gg.sum()}개")
    return out


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


def have_today():
    """오늘 날짜 산불예보가 이미 로그에 있는지 (--if-missing 일 때 다시 받지 않으려고)."""
    if not LOG_PATH.exists():
        return False
    log = pd.read_csv(LOG_PATH, encoding=ENCODING)
    return (log["date"].astype(str) == datetime.now().strftime("%Y-%m-%d")).any()


if __name__ == "__main__":
    import sys
    # --if-missing: 오늘 값이 이미 있으면 건너뜀. 12:10 에 맥이 잠들어 있었을 때를 대비해
    #               기상 수집(12:50·13:50·17:50) 때마다 한 번 더 확인하는 용도
    if "--if-missing" in sys.argv and have_today():
        print("[2단계] 산불위험예보: 오늘 값 있음 → 건너뜀")
        raise SystemExit
    print("[2단계] 산불위험예보 수집")
    df = collect(read_key(FIRE_KEY_FILE))
    # 하루에 2번 받으면 같은 날짜는 '나중 것'만 남긴다
    append_log(df, LOG_PATH, ["mountain_id", "date"])
