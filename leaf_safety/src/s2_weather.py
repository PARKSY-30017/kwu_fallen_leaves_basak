"""
================================================================
s2_weather.py  |  [2단계] 기상 수집
================================================================
[목적]       21개 산의 시간별 날씨(기온·습도·강수·풍속)를 모아 로그에 쌓는다.
             두 가지 방법을 쓴다.
               ① 실시간 : 기상청 초단기실황 (산별 5km 격자, 매시간 실행)
               ② 과거   : 기상청 ASOS 서울 관측소(108) 시간자료 (어제까지)
                          → 48시간 강수 등 과거 값이 필요해서 10월 1일부터 채워 둔다.
[입력]       data/master/mountain_master.csv (nx, ny)  /  keys/kma_key.txt
[출력]       data/log/weather_log.csv
             mountain_id | datetime | temp | humidity | rain_mm | wind_ms | source
[실행]       python src/s2_weather.py              ← 초단기실황: 최근 24시간 중 빠진 시각 채우기 (예약 실행)
             python src/s2_weather.py --backfill   ← 과거 기간 채우기 (처음 1번, 이후 하루 1번)
[주의]       ① ASOS 는 서울 관측소 1곳 값이라 21개 산이 같은 값을 갖는다 (source 열로 구분).
             ② 초단기실황은 매시 40분 이후에 그 시각 자료가 올라온다 → 50분에 실행 권장.
             ③ API 오류가 나도 프로그램이 멈추지 않게 try/except 로 감쌌다.

[새로 쓰는 도구: requests 한 줄 요약]
  requests.get(주소, params=딕셔너리)  → 웹 서버에 "이 조건으로 데이터 주세요" 요청
  .json()                              → 받은 글자(JSON)를 파이썬 딕셔너리로 바꿈

[전체 흐름]
  실시간  STEP 1. 산 정보표에서 격자(nx, ny) 읽기 → 같은 격자는 한 번만 요청
          STEP 2. 최근 24시간 중 로그에 없는 시각만 요청 (API 가 하루치 과거 조회를 지원)
          STEP 3. 응답 → 표 (category 별 값을 열로)
          STEP 4. 로그에 이어 붙이기
  과거    STEP 1. 로그에 이미 있는 날짜 확인 → 빠진 날짜만 요청
          STEP 2. ASOS 30일씩 나눠 요청
          STEP 3. 모든 산에 같은 값 복사
          STEP 4. 이미 있는 시각은 빼고(초단기실황을 덮어쓰지 않게) 로그에 이어 붙이기
"""
import sys
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import requests
from config import MASTER, LOG, KMA_KEY_FILE, KMA_NCST_URL, ASOS_URL, ASOS_STATION, START_DATE, ENCODING
from utils import append_log, read_key, api_error, safe_err

LOG_PATH = LOG / "weather_log.csv"
KEY_COLS = ["mountain_id", "datetime"]
COLS = ["mountain_id", "datetime", "temp", "humidity", "rain_mm", "wind_ms", "source"]


def load_master():
    return pd.read_csv(MASTER / "mountain_master.csv", encoding=ENCODING)


def to_float(value):
    """'강수없음', '', None 같은 값을 숫자로 바꾼다. 바꿀 수 없으면 NaN."""
    if value in (None, "", "-"):
        return np.nan
    if isinstance(value, str) and "없음" in value:
        return 0.0
    try:
        return float(str(value).replace("mm", ""))
    except ValueError:
        return np.nan


# ════════════════════════════════════════════════════════════
# ① 실시간: 초단기실황
# ════════════════════════════════════════════════════════════
def request_ncst(key, base_date, base_time, nx, ny):
    """초단기실황 1회 요청. 성공하면 item 목록, 실패하면 None."""
    params = {
        "serviceKey": key, "pageNo": 1, "numOfRows": 100, "dataType": "JSON",
        "base_date": base_date, "base_time": base_time, "nx": nx, "ny": ny,
    }
    try:
        res = requests.get(KMA_NCST_URL, params=params, timeout=10)
        data = res.json()
        err = api_error(data)                             # 키 오류, 자료 없음 등
        if err:
            print(f"    초단기실황 오류 ({base_date} {base_time}): {err}")
            return None
        return data["response"]["body"]["items"]["item"]
    except Exception as e:                                # 인터넷 끊김, 형식 오류 등
        print(f"    요청 실패 ({base_date} {base_time}, {nx},{ny}): {safe_err(e)}")
        return None


def collect_realtime(key, hours_back=24):
    """
    초단기실황을 지금부터 hours_back 시간 전까지 받는다 (API 가 최근 하루치를 조회해 준다).
    → 하루 몇 번만 실행해도 시간별 강수(RN1)가 빠짐없이 쌓인다 (미끄럼 '48시간 강수'에 필요).
    이미 로그에 있는 시각은 다시 요청하지 않는다.
    """
    master = load_master()
    grids = master[["nx", "ny"]].drop_duplicates()                  # STEP 1. 같은 격자는 한 번만
    have = set()
    if LOG_PATH.exists():                                            # 이미 받은 (산, 시각)
        old = pd.read_csv(LOG_PATH, encoding=ENCODING)
        old = old[old["source"] == "초단기실황"]
        have = set(zip(old["mountain_id"], old["datetime"].astype(str)))

    now = datetime.now() - timedelta(minutes=40)                     # 매시 40분 이후에 그 시각 자료가 올라옴
    hours = [(now - timedelta(hours=h)).replace(minute=0, second=0, microsecond=0) for h in range(hours_back)]
    rows, asked, fails = [], 0, 0
    for _, g in grids.iterrows():
        if fails >= 5:                                               # 5번 연속 실패 → 인터넷·키 문제로 보고 중단
            print("  ⚠ 연속 5번 실패해서 이번 수집을 멈춥니다 (인터넷 연결·키 확인). 다음 실행 때 빠진 시각을 다시 채웁니다.")
            break
        mids = master.loc[(master["nx"] == g["nx"]) & (master["ny"] == g["ny"]), "mountain_id"].tolist()
        for base in hours:                                           # STEP 2. 시각마다
            stamp = base.strftime("%Y-%m-%d %H:00")
            if all((m, stamp) in have for m in mids):                # 이미 있으면 건너뜀
                continue
            items = request_ncst(key, base.strftime("%Y%m%d"), base.strftime("%H00"), g["nx"], g["ny"])
            asked += 1
            if not items:
                fails += 1
                if fails >= 5:
                    break
                continue
            fails = 0
            values = {it["category"]: it["obsrValue"] for it in items}   # STEP 3. {T1H: 12.3, ...}
            for mid in mids:                                          # 같은 격자를 쓰는 산 전부에
                rows.append({"mountain_id": mid, "datetime": stamp,
                             "temp": to_float(values.get("T1H")), "humidity": to_float(values.get("REH")),
                             "rain_mm": to_float(values.get("RN1")), "wind_ms": to_float(values.get("WSD")),
                             "source": "초단기실황"})
    print(f"  요청 {asked}회, 새 자료 {len(rows)}줄 (격자 {len(grids)}개 × 최근 {hours_back}시간 중 빠진 시각)")
    return pd.DataFrame(rows, columns=COLS)


# ════════════════════════════════════════════════════════════
# ② 과거: ASOS 서울(108)
# ════════════════════════════════════════════════════════════
def request_asos(key, start, end):
    """ASOS 시간자료 요청. start, end 는 'YYYYMMDD'. 최대 999행(약 41일)."""
    params = {
        "serviceKey": key, "pageNo": 1, "numOfRows": 999, "dataType": "JSON",
        "dataCd": "ASOS", "dateCd": "HR", "stnIds": ASOS_STATION,
        "startDt": start, "startHh": "00", "endDt": end, "endHh": "23",
    }
    try:
        res = requests.get(ASOS_URL, params=params, timeout=20)
        try:
            data = res.json()
        except ValueError:                                # JSON 이 아닌 응답 (XML 오류 등)
            print(f"    ASOS 응답이 JSON 이 아님: {res.text[:200]}")
            return []
        err = api_error(data)
        if err:
            print(f"    ASOS 오류: {err}")
            return []
        return data["response"]["body"]["items"]["item"]
    except Exception as e:
        print(f"    ASOS 요청 실패 ({start}~{end}): {safe_err(e)}")
        return []


def collect_backfill(key):
    master = load_master()
    yesterday = (datetime.now() - timedelta(days=1)).date()
    start = pd.to_datetime(START_DATE).date()

    # STEP 1. 이미 24시간이 다 있는 날짜는 건너뛴다 (초단기실황이든 ASOS 든)
    #   (ASOS 는 어제 자료가 다음 날 오전에 다 올라와서, 새벽에 받으면 하루가 덜 채워질 수 있음)
    done, have = set(), set()
    if LOG_PATH.exists():
        log = pd.read_csv(LOG_PATH, encoding=ENCODING)
        have = set(zip(log["mountain_id"], log["datetime"].astype(str)))       # 이미 있는 (산, 시각)
        hours = log.groupby(log["datetime"].astype(str).str[:10])["datetime"].nunique()   # 날짜별 시간 수
        done = set(hours[hours >= 24].index)

    # STEP 2. 30일씩 나눠서 요청
    rows = []
    cur = start
    while cur <= yesterday:
        end = min(cur + timedelta(days=29), yesterday)
        days = pd.date_range(cur, end).strftime("%Y-%m-%d")
        if set(days) <= done:                     # 이미 다 있으면 건너뜀 (5주차 집합)
            cur = end + timedelta(days=1)
            continue
        print(f"  ASOS 요청: {cur} ~ {end}")
        for it in request_asos(key, cur.strftime("%Y%m%d"), end.strftime("%Y%m%d")):
            # STEP 3. 모든 산에 같은 값 복사
            for mid in master["mountain_id"]:
                rows.append({
                    "mountain_id": mid,
                    "datetime": it["tm"][:13] + ":00",      # '2026-10-01 13:00'
                    "temp": to_float(it.get("ta")),
                    "humidity": to_float(it.get("hm")),
                    "rain_mm": to_float(it.get("rn")) if it.get("rn") else 0.0,   # 빈칸 = 비 안 옴
                    "wind_ms": to_float(it.get("ws")),
                    "source": "ASOS108",
                })
        cur = end + timedelta(days=1)
    # STEP 4. 이미 있는 시각(특히 산 근처 격자 값인 초단기실황)은 ASOS 로 덮어쓰지 않는다
    rows = [r for r in rows if (r["mountain_id"], r["datetime"]) not in have]
    print(f"  빈 시각만 채움: {len(rows)}줄")
    return pd.DataFrame(rows, columns=COLS)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--backfill" in args:
        print("[2단계] 기상: ASOS 로 과거 기간 채우기")
        df = collect_backfill(read_key(KMA_KEY_FILE))
    else:
        print("[2단계] 기상: 초단기실황 1회 수집")
        df = collect_realtime(read_key(KMA_KEY_FILE))
    append_log(df, LOG_PATH, KEY_COLS)
