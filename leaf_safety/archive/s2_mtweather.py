"""
================================================================
s2_mtweather.py  |  [2단계] 산악기상 관측 수집 (매시간 + 과거 낮 12시 채우기)
================================================================
[목적]       산림청 국립산림과학원 산악기상관측망에서 "산 위 관측소"의 기온·습도·풍속을 받는다.
             도시 격자(초단기실황)·종로 관측소(ASOS)보다 실제 산 날씨에 가까워서,
             관측소가 있는 산은 FFMC 의 낮 12시 입력값을 이 값으로 바꿔 쓴다.
[대상]       서울 관측소(지역코드 1) 중 21개 산과 연결되는 5곳
             관악산, 봉산, 수락산, 용마산, (구룡산 → 대모산, 인접 관측소)
[입력]       keys/kma_key.txt (공공데이터포털 키, 산악기상정보 활용신청 필요)
             config.MT_STATION_MAP (관측소 이름 → 산)
[출력]       data/log/mtweather_log.csv
             mountain_id | datetime | obsid | obsname | temp | humidity | wind_ms | rain_raw | source
             data/master/mt_stations.csv   ← 서울 관측소 목록과 연결된 산
             data/log/mtweather_raw/       ← API 원본 응답 (확인용, 가장 최근 것)
[실행]       python src/s2_mtweather.py              ← 지금 값 (run_hourly.sh 가 매시간 실행)
             python src/s2_mtweather.py --backfill   ← 10월 1일부터 매일 11·12·13시 값 채우기
[주의]       ① 관측시각(tm)을 지정하지 않으면 값이 '-' 로 온다 → 항상 tm(YYYYMMDDHHMM)을 넣어 요청한다.
             ② 관측 직후에는 아직 값이 없을 수 있어서 10분, 20분, 30분 전 … 순서로 다시 시도한다.
             ③ 기온·습도·풍속은 지상 2m 값(tm2m, hm2m, ws2m) (낙엽층과 가까운 높이).
             ④ 강수(rn)는 누적 방식이 불분명해 rain_raw 로만 기록하고 FFMC 에는 쓰지 않는다.

[전체 흐름]
  STEP 1. 요청할 관측시각 정하기 (지금: 10분 단위로 내림 / 과거: 날짜별 11·12·13시)
  STEP 2. 서울 관측소 값 받기 (값이 '-' 면 조금 이전 시각으로 다시)
  STEP 3. 관측소 이름 → 산 연결
  STEP 4. 로그에 이어 붙이기
"""
import json
import sys
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import requests
from config import LOG, MASTER, MT_KEY_FILE, MT_BASE, MT_OPERATIONS, MT_LOCAL_AREA, MT_STATION_MAP, START_DATE
from utils import append_log, read_key, api_error, save_and_check, safe_err

LOG_PATH = LOG / "mtweather_log.csv"
RAW_DIR = LOG / "mtweather_raw"


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


def request(key, tm):
    """관측시각 tm(YYYYMMDDHHMM)의 서울 관측소 값. (items, 오류문장)"""
    params = {"serviceKey": key, "pageNo": 1, "numOfRows": 100, "_type": "json",
              "localArea": MT_LOCAL_AREA, "tm": tm}
    try:
        data = requests.get(f"{MT_BASE}/{MT_OPERATIONS[0]}", params=params, timeout=20).json()
    except Exception as e:
        return [], f"응답을 읽지 못함 ({safe_err(e)})", None
    err = api_error(data)
    if err:
        return [], err, data
    items = (data["response"]["body"].get("items") or {})
    items = items.get("item", []) if isinstance(items, dict) else items
    return ([items] if isinstance(items, dict) else items), None, data


def has_values(items):
    """연결 대상 관측소 중 하나라도 기온 값이 있으면 True ('-' 만 있으면 False)."""
    return any(to_float(it.get("tm2m")) == to_float(it.get("tm2m"))          # NaN 이 아니면
               for it in items if str(it.get("obsname")) in MT_STATION_MAP)


def to_rows(items, tm_used):
    """STEP 3. 응답 → 산에 연결된 관측소 줄만 표로."""
    rows = []
    for it in items:
        mid = MT_STATION_MAP.get(str(it.get("obsname", "")))
        if not mid:
            continue
        t = pd.to_datetime(str(it.get("tm", "")), errors="coerce")
        if pd.isna(t):
            t = tm_used
        rows.append({
            "mountain_id": mid, "datetime": t.strftime("%Y-%m-%d %H:00"),
            "obsid": it.get("obsid"), "obsname": it.get("obsname"),
            "temp": to_float(it.get("tm2m")), "humidity": to_float(it.get("hm2m")),
            "wind_ms": to_float(it.get("ws2m")), "rain_raw": to_float(it.get("rn")),
            "source": "산악기상",
        })
    return rows


def fetch_at(key, when, tries=(0, 10, 20, 30, 60)):
    """STEP 2. when 시각 값 요청. 값이 비어 있으면 몇 분 전으로 다시 시도."""
    for back in tries:
        t = when - timedelta(minutes=back)
        items, err, raw = request(key, t.strftime("%Y%m%d%H%M"))
        if err:
            print(f"    오류 ({t:%m-%d %H:%M}): {err}")
            return [], None, raw
        if has_values(items):
            return items, t, raw
    return items, None, raw


def save_stations(items):
    """서울 관측소 목록과 연결된 산을 저장 (확인용)."""
    st = pd.DataFrame([{"obsid": it.get("obsid"), "obsname": it.get("obsname"),
                        "mountain_id": MT_STATION_MAP.get(str(it.get("obsname")), "")} for it in items])
    if len(st):
        save_and_check(st.sort_values("obsid"), MASTER / "mt_stations.csv")


def collect_now(key):
    now = datetime.now()
    when = now.replace(minute=now.minute // 10 * 10, second=0, microsecond=0)   # STEP 1. 10분 단위 내림
    items, used, raw = fetch_at(key, when)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    with open(RAW_DIR / "latest.json", "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
    save_stations(items)
    if used is None:
        print("  ⚠ 값이 있는 관측 시각을 찾지 못했습니다 (모두 '-'). raw/latest.json 확인")
        return None
    rows = to_rows(items, used)
    print(f"  관측시각 {used:%Y-%m-%d %H:%M} → {[(r['obsname'], r['temp'], r['humidity']) for r in rows]}")
    return pd.DataFrame(rows)


def collect_backfill(key):
    """START_DATE ~ 어제, 매일 11·12·13시 (FFMC 낮 12시 입력에 필요한 시간만)."""
    done = set()
    if LOG_PATH.exists():
        old = pd.read_csv(LOG_PATH, encoding="utf-8-sig")
        done = set(old["datetime"].dropna())
    rows = []
    days = pd.date_range(START_DATE, datetime.now().date() - timedelta(days=1))
    for d in days:
        for h in (11, 12, 13):
            when = d.to_pydatetime().replace(hour=h)
            if when.strftime("%Y-%m-%d %H:00") in done:
                continue
            items, used, _ = fetch_at(key, when, tries=(0, 10, 20))
            if used is not None:
                rows += to_rows(items, used)
        print(f"  {d:%m-%d} 완료 (누적 {len(rows)}줄)")
    return pd.DataFrame(rows)


if __name__ == "__main__":
    key = read_key(MT_KEY_FILE)
    if "--backfill" in sys.argv:
        print("[2단계] 산악기상: 과거 낮 시간 채우기")
        df = collect_backfill(key)
    else:
        print("[2단계] 산악기상 관측 수집")
        df = collect_now(key)
    # 한 산에 관측소가 여러 곳이면 모두 기록 (합칠 때 평균)
    append_log(df, LOG_PATH, ["mountain_id", "obsid", "datetime"])
