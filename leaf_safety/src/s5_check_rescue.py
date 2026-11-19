"""
================================================================
s5_check_rescue.py  |  [5단계 · 검증7] 실제 산악사고(경기도 119 구조)와 비교
================================================================
[목적]       2025년 가을 실제 산악사고(실족·조난 등)로 두 가지를 확인한다.
               7-1  낙엽 시기: 단풍 절정 이후 사고가 늘고, 절정 + 45일 무렵 줄어드는가?
                    → 낙엽 신호(③) 끝나는 날(절정 후 ○일) 근거
               7-2  최근 강수: 48시간 강수 ≥ 1mm 인 날 사고가 더 많은가? (평일·주말 나눠서)
                    → 미끄럼 신호 ① 점검
[입력]       data/log/rescue_log.csv           (s5_rescue_collect.py, 우리 산의 경기 쪽 동네 산악사고)
             data/master/mountain_master.csv   (산별 예상 절정일 → 2025년에는 같은 월·일로 가정)
             keys/kma_key.txt                  (ASOS 2025년 시간 강수, 처음 한 번 받아서 저장)
[출력]       data/log/asos_2025_validation.csv   (2025.9~12 서울 ASOS 시간자료, 다시 받지 않게 저장)
             outputs/검증7_1_절정후_사고.csv, 검증7_2_강수별_사고.csv, 검증7_사고추이.png
[실행]       python src/s5_check_rescue.py

[⚠ 해석할 때 꼭 함께 적을 것]
  · 사고 수는 '위험'뿐 아니라 '등산객 수'에 크게 좌우된다. 단풍철·맑은 주말에 사람이 몰리고,
    비 오는 날은 등산객이 줄어 사고가 오히려 적을 수 있다 → 7-2 는 평일·주말을 나눠 보고 '경향'으로만 해석.
  · 2025년 산별 절정일은 2026년 국립수목원 예측일의 월·일을 그대로 쓴다 (2025년 산별 예측값이 없음).
  · 사고 위치는 읍면동 단위라, 그 동네의 산 사고를 그 산 사고로 본다 (config.RESCUE_AREAS).
  · 경기 쪽 7개 산 중 북한산·수락산·불암산·관악산·청계산(+봉산 소수)만 해당. 이 산들은 낙엽 축적 가능성이
    '보통·낮음'이라 신호 ③은 항상 0 → 여기서는 시기(7-1)와 강수(7-2)를 따로 본다.

[전체 흐름]
  STEP 1. 사고 기록 + 산별 절정일 → 절정 기준 경과일
  STEP 2. 7-1 절정 전 / 절정~+45일 / +46일~ 구간별 하루 평균 사고 수
  STEP 3. ASOS 2025 시간 강수 → 날짜별 48시간 강수
  STEP 4. 7-2 강수 신호 있는 날 / 없는 날 하루 평균 사고 수 (평일·주말)
  STEP 5. 그래프
"""
import pandas as pd
from config import LOG, MASTER, OUTPUTS, ENCODING, KMA_KEY_FILE, SLIP_RAIN_MM, SLIP_RAIN_HOURS
from utils import save_and_check, set_korean_font, read_key

RESCUE = LOG / "rescue_log.csv"
ASOS_CACHE = LOG / "asos_2025_validation.csv"
YEAR = 2025
LEAF_DAYS = 45                       # 비교할 '절정 후 ○일' (낙엽 신호 끝나는 날 후보)
PERIOD = (f"{YEAR}-09-01", f"{YEAR}-12-31")


def load_accidents():
    """STEP 1. 2025년 9~12월 사고 + 산별 절정일(2026 예측의 월·일) → 절정 기준 경과일."""
    acc = pd.read_csv(RESCUE, encoding=ENCODING)
    acc = acc[(acc["date"] >= PERIOD[0]) & (acc["date"] <= PERIOD[1])].copy()
    master = pd.read_csv(MASTER / "mountain_master.csv", encoding=ENCODING)
    peak = {m: pd.Timestamp(f"{YEAR}-{d[5:]}") for m, d in zip(master["mountain_id"], master["peak_date"])}
    acc["dt"] = pd.to_datetime(acc["date"])
    acc["days_after_peak"] = [(d - peak[m]).days for d, m in zip(acc["dt"], acc["mountain_id"])]
    acc["weekend"] = acc["dt"].dt.dayofweek >= 5
    names = dict(zip(master["mountain_id"], master["mountain_name"]))
    return acc, peak, names


def phase_table(acc, peak):
    """STEP 2. 산마다 구간별 날짜 수를 세고, 하루 평균 사고 수를 구한다 (구간 길이가 달라서 '하루 평균'으로 비교)."""
    bins = [(-60, -1, "절정 전 60일"), (0, LEAF_DAYS, f"절정 ~ +{LEAF_DAYS}일"), (LEAF_DAYS + 1, LEAF_DAYS + 45, f"+{LEAF_DAYS + 1}~+{LEAF_DAYS + 45}일")]
    rows = []
    for lo, hi, label in bins:
        days = 0
        n = 0
        for mid, p in peak.items():
            if mid not in set(acc["mountain_id"]):
                continue
            win = pd.date_range(p + pd.Timedelta(days=lo), p + pd.Timedelta(days=hi))
            win = win[(win >= PERIOD[0]) & (win <= PERIOD[1])]
            days += len(win)                                          # 산 × 날짜 수
            n += ((acc["mountain_id"] == mid) & acc["days_after_peak"].between(lo, hi)).sum()
        rows.append({"구간": label, "산×날짜": days, "사고 수": int(n),
                     "하루 평균(산당)": round(n / days, 3) if days else None})
    return pd.DataFrame(rows)


def asos_rain():
    """STEP 3. 서울 ASOS(108) 2025년 시간 강수. 처음 한 번만 API 로 받고 이후에는 저장본을 읽는다."""
    if ASOS_CACHE.exists():
        return pd.read_csv(ASOS_CACHE, encoding=ENCODING)
    from s2_weather import request_asos                               # 지금 쓰는 ASOS 요청 함수 재사용
    key = read_key(KMA_KEY_FILE)
    items = []
    for start, end in [("20250828", "20251015"), ("20251016", "20251130"), ("20251201", "20251231")]:
        items += request_asos(key, start, end)
    w = pd.DataFrame([{"datetime": it["tm"][:13] + ":00",
                       "rain_mm": float(it["rn"]) if it.get("rn") not in (None, "") else 0.0} for it in items])
    save_and_check(w, ASOS_CACHE)
    return w


def rain_by_day(w):
    """날짜 D 의 48시간 강수 = D 23시까지 48시간 합계 (우리 점수와 같은 창)."""
    s = w.assign(dt=pd.to_datetime(w["datetime"])).set_index("dt")["rain_mm"].sort_index()
    days = pd.date_range(*PERIOD)
    out = []
    for d in days:
        end = d + pd.Timedelta(hours=23)
        win = s[(s.index > end - pd.Timedelta(hours=SLIP_RAIN_HOURS)) & (s.index <= end)]
        out.append({"date": d.strftime("%Y-%m-%d"), "rain_48h": round(win.sum(), 1), "hours": int(win.count())})
    return pd.DataFrame(out)


def rain_table(acc, rain, mids):
    """STEP 4. 강수 신호(48시간 ≥ 1mm) 있는 날 / 없는 날, 평일 / 주말로 나눠 하루 평균 사고 수."""
    daily = rain[rain["hours"] >= 40].copy()
    daily["dt"] = pd.to_datetime(daily["date"])
    daily["weekend"] = daily["dt"].dt.dayofweek >= 5
    daily["rain_signal"] = daily["rain_48h"] >= SLIP_RAIN_MM
    counts = acc.groupby("date").size()
    daily["accidents"] = daily["date"].map(counts).fillna(0)
    t = (daily.groupby(["weekend", "rain_signal"])["accidents"].agg(["count", "sum", "mean"])
         .reset_index().rename(columns={"count": "날짜 수", "sum": "사고 수", "mean": "하루 평균 사고"}))
    t["요일"] = t["weekend"].map({True: "주말", False: "평일"})
    t["최근 48시간 강수"] = t["rain_signal"].map({True: f"≥ {SLIP_RAIN_MM:g}mm", False: "없음"})
    t["하루 평균 사고"] = t["하루 평균 사고"].round(2)
    return t[["요일", "최근 48시간 강수", "날짜 수", "사고 수", "하루 평균 사고"]], daily


def validate():
    print("[검증7] 2025년 실제 산악사고와 비교")
    acc, peak, names = load_accidents()
    mids = sorted(acc["mountain_id"].unique())
    print(f"  사고 {len(acc)}건 (2025.9~12) · 산별: " + ", ".join(f"{names[m]} {int((acc['mountain_id'] == m).sum())}" for m in mids))
    OUTPUTS.mkdir(exist_ok=True)

    t1 = phase_table(acc, {m: peak[m] for m in mids})                  # 7-1
    print("  검증7-1 단풍 절정 기준 구간별 하루 평균 사고 (산당)")
    print(t1.to_string(index=False))
    save_and_check(t1, OUTPUTS / "검증7_1_절정후_사고.csv")

    rain = rain_by_day(asos_rain())                                    # 7-2
    t2, daily = rain_table(acc, rain, mids)
    print("  검증7-2 최근 48시간 강수별 하루 평균 사고 (해당 산 합계)")
    print(t2.to_string(index=False))
    save_and_check(t2, OUTPUTS / "검증7_2_강수별_사고.csv")

    # STEP 5. 그래프: 주별 사고 수 + 48시간 강수
    import matplotlib.pyplot as plt
    set_korean_font()
    wk = daily.set_index("dt")
    fig, ax = plt.subplots(figsize=(12, 4.5))
    ax.bar(wk.index, wk["accidents"], color="#d95f02", label="하루 사고 수")
    ax2 = ax.twinx()
    ax2.plot(wk.index, wk["rain_48h"], color="#1f78b4", lw=1, label="48시간 강수(mm)")
    med_peak = pd.Series([peak[m] for m in mids]).median()
    for x, lab in [(med_peak, "절정(중앙값)"), (med_peak + pd.Timedelta(days=LEAF_DAYS), f"절정+{LEAF_DAYS}일")]:
        ax.axvline(x, ls="--", c="gray")
        ax.text(x, ax.get_ylim()[1] * 0.95, lab, fontsize=9)
    ax.set_title("2025년 9~12월 경기 쪽 산악사고(북한산·수락산·불암산·관악산·청계산 동네)와 48시간 강수")
    plt.tight_layout()
    plt.savefig(OUTPUTS / "검증7_사고추이.png", dpi=150)
    plt.close()
    print("  [그림] outputs/검증7_사고추이.png")


if __name__ == "__main__":
    validate()
