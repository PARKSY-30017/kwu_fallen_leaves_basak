"""
s3_merge_daily.py | [3단계] 시간별 기상 + 산 정보 → "산 하나 × 하루 = 한 줄" 표
[입력]  data/master/mountain_master.csv, data/log/weather_log.csv, data/log/fire_log.csv(공식 산불예보, 참고용)
[출력]  data/processed/mountain_daily_base.csv  (4단계 점수 계산의 재료)
[실행]  python src/s3_merge_daily.py

하루 값 만드는 규칙
  산불용   : 전날 12시~당일 12시 24시간의 최고기온 · 평균 습도 · 평균 풍속 · 강수 (공식 예보 발표 시각에 맞춤)
             → fire_temp_max, fire_hum_mean, fire_wind_mean, rain_24h
  화면용   : 그날 0~23시 최고기온 · 평균 습도 · 평균 풍속 (temp_max, hum_mean, wind_mean)
  미끄러움용: 최근 48시간 강수 · 비 그친 뒤 경과 시간 · 하루 평균 습도
  (구간 끝이 아직 안 온 오늘은 가장 최근에 받은 시각까지)
"""
import pandas as pd
from config import MASTER, LOG, PROCESSED, START_DATE, ENCODING, SLIP_RAIN_HOURS, FIRE_RAIN_END_HOUR
from utils import save_and_check

SOURCE_PRIORITY = {"초단기실황": 0, "ASOS108": 1}   # 같은 시각에 둘 다 있으면 초단기실황 우선
FIRE_COLS = ["fire_index", "fire_grade", "fire_area_gg", "fire_index_gg", "fire_grade_gg",
             "fire_index_max", "fire_grade_max"]


def read_log(name):
    """수집 기록이 있으면 읽고, 없으면 None."""
    path = LOG / name
    if not path.exists():
        print(f"  - {name}: 없음")
        return None
    table = pd.read_csv(path, encoding=ENCODING)
    print(f"  - {name}: {len(table)}행")
    return table


def to_daily(hourly):
    """시간별 기상 → 산·날짜별 하루 값."""
    hourly["priority"] = hourly["source"].map(SOURCE_PRIORITY).fillna(9)
    hourly = hourly.sort_values("priority").drop_duplicates(["mountain_id", "datetime"], keep="first")
    hourly["dt"] = pd.to_datetime(hourly["datetime"])
    hourly["date"] = hourly["dt"].dt.strftime("%Y-%m-%d")

    noon = (hourly[hourly["dt"].dt.hour.between(11, 13)]                     # 화면 참고용 낮 12시 값
            .groupby(["mountain_id", "date"])[["temp", "humidity", "wind_ms"]].mean()
            .rename(columns={"temp": "temp_noon", "humidity": "hum_noon", "wind_ms": "wind_noon"}))
    day = hourly.groupby(["mountain_id", "date"]).agg(
        temp_max=("temp", "max"),
        hum_mean=("humidity", "mean"),
        hum_min=("humidity", "min"),
        wind_mean=("wind_ms", "mean"),
        hours=("datetime", "count"),                                         # 그날 자료가 몇 시간치인지
        weather_source=("source", lambda s: "+".join(sorted(set(s)))),
    )
    # 산불용: 전날 12시 초과 ~ 당일 12시 를 그날로 묶는다 (13시 이후 값은 다음 날로)
    hourly["fire_date"] = (hourly["dt"] + pd.Timedelta(hours=23 - FIRE_RAIN_END_HOUR)).dt.strftime("%Y-%m-%d")
    fire = (hourly.groupby(["mountain_id", "fire_date"])
            .agg(fire_temp_max=("temp", "max"), fire_hum_mean=("humidity", "mean"), fire_wind_mean=("wind_ms", "mean"))
            .rename_axis(["mountain_id", "date"]))
    daily = day.join(noon).join(fire).reset_index()
    daily = daily[daily["date"] >= START_DATE]
    return daily.merge(recent_rain(hourly), on=["mountain_id", "date"], how="left")


def recent_rain(hourly):
    """
    산·날짜마다 최근 강수 요약
      rain_24h          전날 12시 ~ 당일 12시 합계 (산불 강우효과, 공식 예보 발표 시각 기준)
      rain_48h          최근 48시간 합계 (미끄러움)
      rain_48h_hours    48시간 중 값이 있는 시간 수 (적으면 '강수 미확인')
      hours_since_rain  마지막 비 이후 경과 시간 (48시간 안에 비가 없으면 빈칸)
    """
    rows = []
    for mountain_id, group in hourly.groupby("mountain_id"):
        rain = group.set_index("dt")["rain_mm"].sort_index()
        last_time = rain.index.max()
        for date in sorted(group["date"].unique()):
            end = min(pd.Timestamp(date) + pd.Timedelta(hours=23), last_time)                 # 미끄러움: 23시까지
            fire_end = min(pd.Timestamp(date) + pd.Timedelta(hours=FIRE_RAIN_END_HOUR), last_time)  # 산불: 12시까지
            last48 = rain[(rain.index > end - pd.Timedelta(hours=SLIP_RAIN_HOURS)) & (rain.index <= end)]
            last24 = rain[(rain.index > fire_end - pd.Timedelta(hours=24)) & (rain.index <= fire_end)]
            rainy = last48[last48 > 0]
            rows.append({"mountain_id": mountain_id, "date": date,
                         "rain_24h": round(last24.sum(), 1), "rain_48h": round(last48.sum(), 1),
                         "rain_48h_hours": int(last48.notna().sum()), "rain_48h_end": end.strftime("%Y-%m-%d %H:00"),
                         "hours_since_rain": (end - rainy.index.max()).total_seconds() / 3600 if len(rainy) else None})
    return pd.DataFrame(rows)


def add_official_fire(daily, fire):
    """공식 산불위험예보(서울 자치구·경기 시군)를 붙인다. 경기 값이 없던 날은 서울 값이 최고값."""
    if fire is None:
        for col in FIRE_COLS:
            daily[col] = pd.NA
        return daily
    for col in FIRE_COLS:
        if col not in fire.columns:
            fire[col] = pd.NA
    daily = daily.merge(fire[["mountain_id", "date"] + FIRE_COLS], on=["mountain_id", "date"], how="left")
    daily["fire_index_max"] = pd.to_numeric(daily["fire_index_max"], errors="coerce").fillna(daily["fire_index"])
    daily["fire_grade_max"] = daily["fire_grade_max"].fillna(daily["fire_grade"])
    return daily


def build():
    print("[3단계] 데이터 합치기")
    master = pd.read_csv(MASTER / "mountain_master.csv", encoding=ENCODING)
    weather = read_log("weather_log.csv")
    if weather is None:
        raise SystemExit("날씨 기록이 없습니다. 먼저 python src/s2_weather.py 를 실행하세요.")

    daily = to_daily(weather)
    daily = daily.merge(master, on="mountain_id", how="left")              # 산 정보 붙이기
    daily = add_official_fire(daily, read_log("fire_log.csv"))
    daily["days_after_peak"] = (pd.to_datetime(daily["date"]) - pd.to_datetime(daily["peak_date"])).dt.days

    daily = daily.sort_values(["mountain_id", "date"]).reset_index(drop=True)
    numeric = daily.select_dtypes("number").columns
    daily[numeric] = daily[numeric].round(3)
    return save_and_check(daily, PROCESSED / "mountain_daily_base.csv")


if __name__ == "__main__":
    out = build()
    print(out[["mountain_id", "date", "fire_temp_max", "fire_hum_mean", "fire_wind_mean", "rain_24h", "rain_48h",
               "hours_since_rain", "days_after_peak"]].tail(8).to_string(index=False))
