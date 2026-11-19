"""
================================================================
s4_score.py  |  [4단계] 점수 계산 (v3): 낙엽 지수 · 산불위험지수(+낙엽) · 미끄러움 지수
================================================================
[목적]       3단계 표에 아래 열을 더해서 앱이 읽을 최종 표를 만든다. (숫자 기준은 전부 config.py)

  ① 낙엽 (단풍 절정 2주 전 ~ 6주 후, 절정 이후 가중치가 더 큼)
       leaf_weight     기간 가중치: 절정 14일 전~전날 0.5 / 절정~42일 후 1.0 / 그 외 0
       leaf_index      낙엽 지수 0~1 = 낙엽활엽수림 비율 × 기간 가중치
       leaf_level      높음(≥0.5) / 보통(≥0.25) / 낮음 / 축적 기간 아님
  ② 산불 = 국가산불위험예보시스템 산불위험지수(FFDRI, '24.7. 산불연구과) + 낙엽지수 항
       dwi             기상지수 = 사전기상지수 재분류(1~10) × 강우효과(RNE)
       fmi, tmi        임상지수·지형지수 (1단계 산 기본표에서)
       lmi             낙엽지수 0~10 = 10 × leaf_index
       day_weight      일 가중치 (10월 0.61, 11월 0.78 …)
       ffdri_base      공식 산식 그대로 = (7×dwi + 1.5×fmi + 1.5×tmi) × day_weight           ← 공식 예보와 비교용
       ffdri           우리 지수 = (7×dwi + 1.5×fmi + 1.5×tmi + 1.5×lmi) × day_weight, 최대 100
       ffdri_level     낮음(~50) / 다소높음(51~65) / 높음(66~85) / 매우높음(86~)  (공식 등급 구간)
  ③ 미끄러움 (0~100, 프로젝트 설계)
       slip_wet        습윤 W = (1 − 비 그친 뒤 경과시간/48) × 평균 습도/100   (48시간 강수 ≥ 1mm 일 때만)
       slip_slope      경사 S = min(평균 경사 / 20°, 1)
       slip_index      100 × (0.6×W + 0.4×leaf_index) × (0.5 + 0.5×S)
       slip_level      낮음(~25) / 보통(25~50) / 높음(50~75) / 매우높음(75~)
       slip_note       '강수 미확인' 등 주의 문구

[입력]       data/processed/mountain_daily_base.csv
[출력]       data/processed/mountain_daily.csv     ← 앱이 읽는 최종 표 (지금까지)
             data/processed/mountain_forecast.csv  ← 내일·모레 예상 (단기예보가 있을 때만)
[실행]       python src/s4_score.py

[⚠ 가정 (발표 때 함께 적을 것)]
  · 공식 시스템은 시간·100m 격자 자료로 계산한다. 우리는 산마다 하루 값으로 계산한다
    (전날 12시~당일 12시 24시간의 최고기온 · 평균 습도 · 평균 풍속 · 강우 합계).
  · 지형지수를 0~10 으로 환산한 것, 발화지점 위치를 산 안 상대 높이로 나눈 것, 낙엽지수 항(1.5배)은 프로젝트 가정.
  · 미끄러움 지수의 가중치(0.6/0.4)와 등급 구간은 팀이 정한 값이며 공식 지수가 아니다.

[전체 흐름]
  STEP 1. 낙엽 지수
  STEP 2. 산불위험지수 (기상지수 → + 임상·지형 → 일 가중치 → + 낙엽)
  STEP 3. 미끄러움 지수
  STEP 4. 저장 + 검산
  STEP 5. 내일·모레 예상 (단기예보로 같은 계산)
"""
import math
import numpy as np
import pandas as pd
from config import (PROCESSED, LOG, ENCODING, LEAF_BEFORE_DAYS, LEAF_AFTER_DAYS, LEAF_W_BEFORE, LEAF_W_AFTER,
                    LEAF_BANDS, LEAF_POT_HIGH, FIRE_RAIN_END_HOUR, FIRE_WEATHER_NOON, LEAF_POT_MID, FIRE_W, DWI_COEF, DWI_RECLASS, RNE_TABLE, DAY_WEIGHT,
                    DAY_WEIGHT_3_4, FIRE_BANDS, SLIP_RAIN_HOURS, SLIP_RAIN_MM, SLIP_RAIN_MIN_HOURS, SLIP_W_WET,
                    SLIP_W_LEAF, SLIP_SLOPE_FULL_DEG, SLIP_BANDS)
from utils import save_and_check


def band(value, table):
    """(기준, 이름) 표에서 value 이상인 첫 이름. 빈 값이면 '자료없음'."""
    if pd.isna(value):
        return "자료없음"
    for cut, name in table:
        if value >= cut:
            return name
    return table[-1][1]


# ════════════════════════════════════════════════════════════
# STEP 1. 낙엽 지수
# ════════════════════════════════════════════════════════════
def leaf_weight(days):
    """단풍 절정일 기준 경과일 → 기간 가중치 (절정 2주 전 0.5, 절정~6주 후 1.0, 그 외 0)."""
    if pd.isna(days):
        return np.nan
    if -LEAF_BEFORE_DAYS <= days < 0:
        return LEAF_W_BEFORE
    if 0 <= days <= LEAF_AFTER_DAYS:
        return LEAF_W_AFTER
    return 0.0


def leaf_potential(ratio):
    """(참고) 낙엽활엽수림 비율만으로 본 축적 가능성."""
    if pd.isna(ratio):
        return "자료없음"
    return "높음" if ratio >= LEAF_POT_HIGH else "보통" if ratio >= LEAF_POT_MID else "낮음"


def peak_text(days):
    if pd.isna(days):
        return "-"
    days = int(days)
    return f"절정 {-days}일 전" if days < 0 else "예상 절정일" if days == 0 else f"절정 후 {days}일"


def add_leaf(df):
    df["leaf_weight"] = df["days_after_peak"].apply(leaf_weight)
    df["leaf_index"] = (df["deciduous_ratio"] * df["leaf_weight"]).round(3)
    df["leaf_level"] = df["leaf_index"].apply(lambda v: band(v, LEAF_BANDS))
    df["leaf_potential"] = df["deciduous_ratio"].apply(leaf_potential)
    df["peak_phase"] = df["days_after_peak"].apply(peak_text)
    return df


# ════════════════════════════════════════════════════════════
# STEP 2. 산불위험지수
# ════════════════════════════════════════════════════════════
def season(month):
    return "spring" if month <= 6 else "autumn"


def dwi(tmax, rh, ws, month, eh=None):
    """
    기상지수(재분류 전 단계까지): 사전기상지수 PreDWI → 1~10.
      PreDWI = 1 / (1 + exp(-z)),  z = a + b×최고기온 + c×상대습도 + d×실효습도 + e×평균풍속
      실효습도(eh)는 봄철 식에만 쓰인다. 값이 없으면 상대습도로 대신한다.
    """
    if any(pd.isna(v) for v in (tmax, rh, ws)):
        return np.nan, np.nan
    s = season(month)
    c = DWI_COEF[s]
    eh = rh if eh is None or pd.isna(eh) else eh
    z = c["a"] + c["tmax"] * tmax + c["rh"] * rh + c["eh"] * eh + c["ws"] * ws
    pre = 1 / (1 + math.exp(-z))
    level = next(i + 1 for i, top in enumerate(DWI_RECLASS[s]) if pre <= top)
    return round(pre, 4), level


def rne(rain_mm):
    """강우효과: 1mm 미만 1, 1~5mm 0.5, 5~50mm 0.4, 50~100mm 0.2, 100mm 이상 0.1."""
    if pd.isna(rain_mm):
        return 1.0
    return next(v for top, v in RNE_TABLE if rain_mm < top)


def day_weight(date):
    d = pd.Timestamp(date)
    if d.month in DAY_WEIGHT_3_4:
        return DAY_WEIGHT_3_4[d.month][min((d.day - 1) // 10, 2)]
    return DAY_WEIGHT[d.month]


def fire_row(r):
    """한 줄(산 × 날짜)의 산불위험지수 계산 결과 (딕셔너리)."""
    month = pd.Timestamp(r["date"]).month
    pick = lambda fire_col, day_col: (r[fire_col] if FIRE_WEATHER_NOON and pd.notna(r.get(fire_col))
                                      else r[day_col])                     # 12시 기준 값, 없으면 하루 값
    pre, level = dwi(pick("fire_temp_max", "temp_max"), pick("fire_hum_mean", "hum_mean"),
                     pick("fire_wind_mean", "wind_mean"), month)
    out = {"pre_dwi": pre, "dwi_class": level, "rne": rne(r["rain_24h"]), "day_weight": day_weight(r["date"])}
    out["dwi"] = level * out["rne"] if pd.notna(level) else np.nan
    out["lmi"] = round(10 * r["leaf_index"], 2) if pd.notna(r["leaf_index"]) else 0.0
    if pd.isna(out["dwi"]) or pd.isna(r.get("fmi")) or pd.isna(r.get("tmi")):
        out["ffdri_base"] = out["ffdri"] = np.nan
    else:
        core = FIRE_W["dwi"] * out["dwi"] + FIRE_W["fmi"] * r["fmi"] + FIRE_W["tmi"] * r["tmi"]
        out["ffdri_base"] = round(core * out["day_weight"], 1)
        out["ffdri"] = round(min((core + FIRE_W["lmi"] * out["lmi"]) * out["day_weight"], 100), 1)
    out["ffdri_level"] = band(out["ffdri"], FIRE_BANDS)
    out["ffdri_level_base"] = band(out["ffdri_base"], FIRE_BANDS)
    return out


def add_fire(df):
    res = pd.DataFrame([fire_row(r) for _, r in df.iterrows()], index=df.index)
    return pd.concat([df.drop(columns=[c for c in res.columns if c in df.columns]), res], axis=1)


# ════════════════════════════════════════════════════════════
# STEP 3. 미끄러움 지수
# ════════════════════════════════════════════════════════════
def slip_row(r, rain_word="강수"):
    hours = r.get("rain_48h_hours")
    rain_known = pd.notna(hours) and hours >= SLIP_RAIN_MIN_HOURS
    notes = []
    wet = 0.0
    if not rain_known:
        notes.append(f"{rain_word} 미확인 (48시간 중 {0 if pd.isna(hours) else int(hours)}시간 자료)")
    elif r["rain_48h"] >= SLIP_RAIN_MM:
        since = r.get("hours_since_rain")
        since = 0.0 if pd.isna(since) else since
        hum = r.get("hum_mean")
        hum = 100.0 if pd.isna(hum) else hum
        wet = max(0.0, 1 - since / SLIP_RAIN_HOURS) * hum / 100
    leaf = 0.0 if pd.isna(r.get("leaf_index")) else r["leaf_index"]
    slope = r.get("slope_mean_deg")
    s = 0.0 if pd.isna(slope) else min(slope / SLIP_SLOPE_FULL_DEG, 1.0)
    if pd.isna(slope):
        notes.append("경사 자료 없음")
    index = 100 * (SLIP_W_WET * wet + SLIP_W_LEAF * leaf) * (0.5 + 0.5 * s)
    return {"slip_wet": round(wet, 3), "slip_slope": round(s, 3), "slip_index": round(index, 1),
            "slip_level": band(index, SLIP_BANDS), "slip_note": " · ".join(notes)}


def add_slip(df, rain_word="강수"):
    res = pd.DataFrame([slip_row(r, rain_word) for _, r in df.iterrows()], index=df.index)
    return pd.concat([df.drop(columns=[c for c in res.columns if c in df.columns]), res], axis=1)


# ════════════════════════════════════════════════════════════
# STEP 5. 내일·모레 예상 (단기예보)
# ════════════════════════════════════════════════════════════
def observed_hourly():
    """실제 관측 시간별 값 {(산, 'YYYY-MM-DD HH:00'): (강수, 습도)} — 예보가 없는 지난 시간을 채울 때 쓴다."""
    path = LOG / "weather_log.csv"
    if not path.exists():
        return {}
    w = pd.read_csv(path, encoding=ENCODING)
    w["p"] = w["source"].map({"초단기실황": 0, "ASOS108": 1}).fillna(9)
    w = w.sort_values("p").drop_duplicates(["mountain_id", "datetime"])
    return {(m, t): rr for m, t, rr in zip(w["mountain_id"], w["datetime"], w["rain_mm"]) if pd.notna(rr)}


def forecast_days(df):
    """
    단기예보가 있는 날(오늘 이후)마다 오늘과 같은 방식으로 계산한다.
      · 산불: 전날 12시~그날 12시 예보의 최고기온 · 평균 습도 · 평균풍속 · 강우 (자료가 20시간 미만이면 그날 0~23시 값)
      · 미끄러움: 그날 23시까지 48시간 강수(예보 시간은 예보 강수, 지난 시간은 관측값) → '강수(예보 포함)'
    """
    path = LOG / "forecast_latest.csv"
    if not path.exists():
        print("  - 단기예보 없음 → 내일 예상 건너뜀 (s2_forecast.py 를 먼저 실행)")
        return None
    fc = pd.read_csv(path, encoding=ENCODING)
    fc["dt"] = pd.to_datetime(fc["datetime"])
    fc["date"] = fc["dt"].dt.strftime("%Y-%m-%d")
    rain = observed_hourly()
    rain.update({(m, t): r for m, t, r in zip(fc["mountain_id"], fc["datetime"], fc["rain_mm"]) if pd.notna(r)})
    daily = fc.groupby(["mountain_id", "date"]).agg(temp_max=("temp", "max"), hum_mean=("humidity", "mean"),
                                                   wind_mean=("wind_ms", "mean"), pop_max=("pop", "max"),
                                                   hours=("dt", "count")).reset_index()
    daily = daily[daily["hours"] >= 20]                                    # 하루 대부분이 예보된 날만
    fc["fire_date"] = (fc["dt"] + pd.Timedelta(hours=23 - FIRE_RAIN_END_HOUR)).dt.strftime("%Y-%m-%d")
    fire = fc.groupby(["mountain_id", "fire_date"]).agg(fire_temp_max=("temp", "max"), fire_hum_mean=("humidity", "mean"),
                                                       fire_wind_mean=("wind_ms", "mean"), fire_hours=("dt", "count"))
    fire = fire[fire["fire_hours"] >= 20].drop(columns="fire_hours").reset_index().rename(columns={"fire_date": "date"})
    daily = daily.merge(fire, on=["mountain_id", "date"], how="left")
    last_obs = df["date"].max()
    daily = daily[daily["date"] > last_obs]
    if daily.empty:
        return None

    rows = []
    for _, d in daily.iterrows():
        end = pd.Timestamp(d["date"]) + pd.Timedelta(hours=23)
        stamps = [(end - pd.Timedelta(hours=i)).strftime("%Y-%m-%d %H:00") for i in range(SLIP_RAIN_HOURS)]
        vals = [(i, rain.get((d["mountain_id"], t))) for i, t in enumerate(stamps)]
        known = [(i, v) for i, v in vals if v is not None]
        wet = [i for i, v in known if v > 0]
        fire_off = 23 - FIRE_RAIN_END_HOUR                                 # 23시 기준 몇 시간 앞이 12시인지
        rows.append({**d.to_dict(), "rain_24h": round(sum(v for i, v in known if fire_off <= i < fire_off + 24), 1),
                     "rain_48h": round(sum(v for _, v in known), 1), "rain_48h_hours": len(known),
                     "hours_since_rain": min(wet) if wet else np.nan})
    out = pd.DataFrame(rows)
    keep = ["mountain_id", "mountain_name", "deciduous_ratio", "peak_date", "fmi", "tmi", "slope_mean_deg"]
    out = out.merge(df.sort_values("date").groupby("mountain_id").last().reset_index()[keep], on="mountain_id", how="left")
    out["days_after_peak"] = (pd.to_datetime(out["date"]) - pd.to_datetime(out["peak_date"])).dt.days
    out["base"] = fc["base"].iloc[0]
    out = add_slip(add_fire(add_leaf(out)), rain_word="강수(예보 포함)")
    return save_and_check(out, PROCESSED / "mountain_forecast.csv")


def score():
    print("[4단계] 점수 계산 (v3)")
    df = pd.read_csv(PROCESSED / "mountain_daily_base.csv", encoding=ENCODING)
    df = add_leaf(df)                                                      # STEP 1
    df = add_fire(df)                                                      # STEP 2
    df = add_slip(df)                                                      # STEP 3
    saved = save_and_check(df, PROCESSED / "mountain_daily.csv")           # STEP 4
    forecast_days(saved)                                                   # STEP 5
    return saved


if __name__ == "__main__":
    out = score()
    print(out[["mountain_name", "date", "leaf_index", "dwi", "ffdri_base", "ffdri", "ffdri_level",
               "fire_grade_max", "slip_wet", "slip_index", "slip_level"]].tail(8).to_string(index=False))
