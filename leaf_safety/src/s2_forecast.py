"""
================================================================
s2_forecast.py  |  [2단계] 기상청 단기예보 수집 (내일·모레 예상용)
================================================================
[목적]       기상청 단기예보(약 3일 뒤까지, 1시간 간격)를 받아서
             ① 시간별 최신 예보표  → 4단계에서 "내일·모레 산불·미끄러움 예상" 계산
             ② 날짜별 예보 요약 기록 → 나중에 "예보가 실제와 맞았나" 검증
             을 만든다.
[입력]       data/master/mountain_master.csv (산별 격자 nx, ny)
             keys/kma_key.txt (초단기실황과 같은 키)
[출력]       data/log/forecast_latest.csv      (매번 새로 덮어씀: 가장 최근 발표 예보)
             mountain_id | base | datetime | temp | humidity | wind_ms | pop | pty | rain_mm | pcp_raw
             data/log/forecast_daily_log.csv   (이어 붙임: 발표 회차별 날짜 요약)
             mountain_id | base | date | rain_sum_mm | pop_max | rain_hours | temp_noon | hum_noon | wind_noon
[실행]       python src/s2_forecast.py

[단기예보 값 이름]
  TMP 기온(℃)  REH 습도(%)  WSD 풍속(m/s)  POP 강수확률(%)
  PTY 강수형태(0 없음, 1 비, 2 비/눈, 3 눈, 4 소나기)
  PCP 1시간 강수량 → 글자로 온다: '강수없음', '1mm 미만', '2.0mm', '30.0~50.0mm', '50.0mm 이상'

[전체 흐름]
  STEP 1. 가장 최근 발표 시각 정하기 (02·05·08·11·14·17·20·23시, 발표 10분 뒤부터)
  STEP 2. 격자마다 한 번씩 요청 (21개 산 → 14개 격자)
  STEP 3. [시각, 값 이름, 값] 긴 표 → 시각마다 한 줄인 넓은 표 (pivot)
  STEP 4. 같은 격자를 쓰는 산 전부에 복사
  STEP 5. 날짜별 요약 → 저장
"""
import re
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import requests
from config import MASTER, LOG, ENCODING, KMA_KEY_FILE, KMA_FCST_URL, FCST_BASE_HOURS
from utils import read_key, api_error, save_and_check, append_log, safe_err

LATEST_PATH = LOG / "forecast_latest.csv"
DAILY_PATH = LOG / "forecast_daily_log.csv"
KEEP = {"TMP": "temp", "REH": "humidity", "WSD": "wind_ms", "POP": "pop", "PTY": "pty", "PCP": "pcp_raw"}


def pcp_to_mm(text):
    """
    PCP 글자 → 숫자(mm)
      '강수없음' → 0,  '1mm 미만' → 0.5,  '2.0mm' → 2.0,
      '30.0~50.0mm' → 30.0 (범위는 아래 값),  '50.0mm 이상' → 50.0
    """
    text = str(text).strip()
    if text in ("", "nan", "-") or "없음" in text:
        return 0.0
    if "미만" in text:
        return 0.5
    found = re.findall(r"\d+(?:\.\d+)?", text)           # 글자 안의 숫자만 뽑기 (9주차 정규표현식)
    return float(found[0]) if found else np.nan


def latest_base(now):
    """STEP 1. 지금 받을 수 있는 가장 최근 발표 시각 (발표 후 10분 지나야 조회됨)."""
    t = now - timedelta(minutes=10)
    for back_day in (0, 1):                                # 오늘 → 안 되면 어제
        day = t - timedelta(days=back_day)
        hours = [h for h in FCST_BASE_HOURS if back_day == 1 or h <= t.hour]
        if hours:
            return day.replace(hour=max(hours), minute=0, second=0, microsecond=0)


def request_fcst(key, base, nx, ny):
    """STEP 2. 격자 하나의 단기예보 전체 (약 3일 × 12가지 값 → 최대 1,000줄)."""
    params = {"serviceKey": key, "pageNo": 1, "numOfRows": 1000, "dataType": "JSON",
              "base_date": base.strftime("%Y%m%d"), "base_time": base.strftime("%H00"), "nx": nx, "ny": ny}
    try:
        data = requests.get(KMA_FCST_URL, params=params, timeout=15).json()
        err = api_error(data)
        if err:
            print(f"    단기예보 오류 ({nx},{ny}): {err}")
            return None
        return data["response"]["body"]["items"]["item"]
    except Exception as e:
        print(f"    요청 실패 ({nx},{ny}): {safe_err(e)}")
        return None


def collect(key):
    master = pd.read_csv(MASTER / "mountain_master.csv", encoding=ENCODING)
    base = latest_base(datetime.now())
    print(f"  발표 시각: {base:%Y-%m-%d %H:00}")

    tables = []
    for _, g in master[["nx", "ny"]].drop_duplicates().iterrows():
        items = request_fcst(key, base, g["nx"], g["ny"])
        if not items:
            continue
        # STEP 3. 긴 표 → 넓은 표
        long = pd.DataFrame(items)
        long = long[long["category"].isin(KEEP)]
        long["datetime"] = pd.to_datetime(long["fcstDate"] + long["fcstTime"], format="%Y%m%d%H%M")
        wide = long.pivot_table(index="datetime", columns="category", values="fcstValue", aggfunc="first")
        wide = wide.rename(columns=KEEP).reset_index()
        # STEP 4. 같은 격자를 쓰는 산 전부에
        for mid in master.loc[(master["nx"] == g["nx"]) & (master["ny"] == g["ny"]), "mountain_id"]:
            t = wide.copy()
            t.insert(0, "mountain_id", mid)
            tables.append(t)

    if not tables:
        return None, None
    fc = pd.concat(tables, ignore_index=True)
    for col in ["temp", "humidity", "wind_ms", "pop", "pty"]:
        fc[col] = pd.to_numeric(fc.get(col), errors="coerce")
    fc["rain_mm"] = fc["pcp_raw"].apply(pcp_to_mm)
    fc.insert(1, "base", base.strftime("%Y-%m-%d %H:00"))

    # STEP 5. 날짜별 요약 (달력 날짜 기준 합계 + 낮 11~13시 평균)
    fc["date"] = fc["datetime"].dt.strftime("%Y-%m-%d")
    noon = fc[fc["datetime"].dt.hour.between(11, 13)]
    daily = fc.groupby(["mountain_id", "base", "date"]).agg(
        rain_sum_mm=("rain_mm", "sum"), pop_max=("pop", "max"),
        rain_hours=("pty", lambda s: int((s > 0).sum())), hours=("datetime", "count")).reset_index()
    noon_mean = noon.groupby(["mountain_id", "date"])[["temp", "humidity", "wind_ms"]].mean().round(1)
    noon_mean.columns = ["temp_noon", "hum_noon", "wind_noon"]
    daily = daily.merge(noon_mean.reset_index(), on=["mountain_id", "date"], how="left")

    fc["datetime"] = fc["datetime"].dt.strftime("%Y-%m-%d %H:00")
    cols = ["mountain_id", "base", "datetime", "temp", "humidity", "wind_ms", "pop", "pty", "rain_mm", "pcp_raw"]
    return fc[cols], daily


if __name__ == "__main__":
    print("[2단계] 기상청 단기예보 수집")
    latest, daily = collect(read_key(KMA_KEY_FILE))
    if latest is None:
        print("  ⚠ 예보를 하나도 받지 못함 (키 활용신청·인터넷 확인)")
    else:
        save_and_check(latest, LATEST_PATH)
        append_log(daily, DAILY_PATH, ["mountain_id", "base", "date"])
        print(daily.groupby("date")[["rain_sum_mm", "pop_max"]].max().to_string())
