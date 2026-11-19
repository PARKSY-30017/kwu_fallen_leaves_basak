"""
================================================================
s5_check_fire.py  |  [5단계] 검증: 우리 지표가 믿을 만한가?
================================================================
[목적]       평가 기준 "결과 검증과 한계"를 채우는 파일.
             현장 측정 없이, 공개된 공식 값과 기상 자료로 우리 계산을 점검한다.
[입력]       data/processed/mountain_daily.csv
[출력]       outputs/검증1_화재주의_공식예보_비교.csv
             outputs/검증2_비온뒤_지수.csv
             outputs/검증3_혼효림_민감도.csv
             outputs/검증5_예보_강수_적중.csv (단기예보가 하루 이상 쌓였을 때)
             outputs/검증_그래프.png
[실행]       python src/s5_check_fire.py

[검증 3가지]
  검증1  우리가 공식 산식으로 다시 계산한 산불위험지수(ffdri_base, 낙엽 반영 전)  vs  공식 산불위험예보
         → 상관(같이 오르내리는가?) + 등급 교차표. 낙엽 항을 더하기 전에 재현이 되는지 확인
  검증2  비 온 날 산불지수는 낮아지고 미끄러움 습윤값은 올라가는가? (계산이 상식대로 움직이는지)
         → 전날 12시~당일 12시 강수 1mm 미만 날과 이상 날의 평균 비교
  검증3  혼효림을 낙엽활엽수로 절반 인정하면 낙엽 축적 가능성 등급이 얼마나 바뀌는가? (정의 민감도)
         → 산별 낙엽 단계 변화
  검증5  '내일 예상'의 재료인 단기예보 강수가 실제와 맞았는가?
         → 전날 발표 예보의 하루 강수(0.5mm 이상 여부) vs 초단기실황 실제 강수, 적중률

"""
import matplotlib.pyplot as plt
import pandas as pd
from config import PROCESSED, OUTPUTS, LOG, ENCODING, SLIP_RAIN_MM as RAIN_WET_MM, LEAF_POT_HIGH, LEAF_POT_MID
from utils import save_and_check, set_korean_font


def validate():
    print("[5단계] 검증")
    df = pd.read_csv(PROCESSED / "mountain_daily.csv", encoding=ENCODING)
    OUTPUTS.mkdir(exist_ok=True)

    # ── 검증 1. 공식 산불위험예보 재현 ─────────────────────────
    c = df.dropna(subset=["ffdri_base", "fire_index"])
    if len(c):
        corr = c["ffdri_base"].corr(c["fire_index"])                      # 피어슨 상관 (-1 ~ 1)
        rank = c["ffdri_base"].rank().corr(c["fire_index"].rank())   # 순위상관 (scipy 없이)
        mae = (c["ffdri_base"] - c["fire_index"]).abs().mean()
        table = pd.crosstab(c["ffdri_level_base"], c["fire_grade"])        # 행 = 우리 재계산 등급, 열 = 공식
        print(f"  검증1 재계산 지수 ↔ 공식 산불위험지수: 상관 {corr:.2f} · 순위상관 {rank:.2f} · 평균 차이 {mae:.1f}점 ({len(c)}개 산·날짜)")
        print(table)
        save_and_check(table.reset_index(), OUTPUTS / "검증1_화재주의_공식예보_비교.csv")
    else:
        corr = float("nan")
        print("  검증1 건너뜀: 산불위험예보 자료가 아직 없음")

    # ── 검증 2. 비 온 날 지수가 상식대로 움직이는가 ─────────────
    d = df.dropna(subset=["rain_24h"]).copy()
    d["비"] = d["rain_24h"].apply(lambda r: f"{RAIN_WET_MM:g}mm 이상" if r >= RAIN_WET_MM else "없음")
    rain_check = d.groupby("비")[["ffdri", "slip_wet", "slip_index"]].agg(["count", "mean"]).round(2)
    rain_check.columns = [f"{a}_{b}" for a, b in rain_check.columns]
    print("  검증2 강수 여부별 평균 (비 온 날: 산불지수↓, 습윤·미끄러움↑ 이어야 정상)")
    print(rain_check.to_string())
    save_and_check(rain_check.reset_index(), OUTPUTS / "검증2_비온뒤_지수.csv")

    # ── 검증 3. 혼효림 정의 민감도 ──────────────────────────────
    #   지금: 낙엽 지수 = 낙엽활엽수 비율 × 시즌 가중치
    #   비교: (낙엽활엽수 비율 + 혼효림 비율 × 0.5) × 시즌 가중치
    def stage(x):
        return "높음" if x >= LEAF_POT_HIGH else ("보통" if x >= LEAF_POT_MID else "낮음")
    peak = df.drop_duplicates("mountain_id")                           # 산마다 한 줄 (비율은 날짜와 무관)
    sens = peak[["mountain_name", "deciduous_ratio", "mixed_ratio", "leaf_potential"]].copy()
    sens["leaf_potential_mixhalf"] = (sens["deciduous_ratio"] + 0.5 * sens["mixed_ratio"]).apply(stage)
    sens["바뀜"] = sens["leaf_potential"] != sens["leaf_potential_mixhalf"]
    print(f"  검증3 혼효림 절반 인정 시 단계가 바뀌는 산: {sens['바뀜'].sum()}개 / {len(sens)}개")
    save_and_check(sens, OUTPUTS / "검증3_혼효림_민감도.csv")

    # ── 검증 5. 단기예보 강수 적중 ─────────────────────────────
    fpath, wpath = LOG / "forecast_daily_log.csv", LOG / "weather_log.csv"
    if fpath.exists() and wpath.exists():
        fc = pd.read_csv(fpath, encoding=ENCODING)
        fc = fc[pd.to_datetime(fc["base"]).dt.date < pd.to_datetime(fc["date"]).dt.date]   # 전날 이전 발표만
        fc = fc.sort_values("base").drop_duplicates(["mountain_id", "date"], keep="last")    # 그중 가장 늦은 발표
        w = pd.read_csv(wpath, encoding=ENCODING)
        w = w[w["source"] == "초단기실황"]
        w["date"] = pd.to_datetime(w["datetime"]).dt.strftime("%Y-%m-%d")
        obs = w.groupby(["mountain_id", "date"]).agg(obs_rain_mm=("rain_mm", "sum"), hours=("rain_mm", "count")).reset_index()
        obs = obs[obs["hours"] >= 20]                                     # 하루 20시간 이상 관측된 날만
        m = fc.merge(obs, on=["mountain_id", "date"])
        if len(m):
            m["예보_비"] = m["rain_sum_mm"] >= RAIN_WET_MM
            m["실제_비"] = m["obs_rain_mm"] >= RAIN_WET_MM
            hit = (m["예보_비"] == m["실제_비"]).mean()
            print(f"  검증5 단기예보 강수 적중률: {hit:.0%}  ({len(m)}개 산·날짜)")
            print(pd.crosstab(m["예보_비"], m["실제_비"]))
            save_and_check(m[["mountain_id", "date", "base", "rain_sum_mm", "obs_rain_mm", "예보_비", "실제_비"]],
                           OUTPUTS / "검증5_예보_강수_적중.csv")
        else:
            print("  검증5 건너뜀: 예보와 실제가 겹치는 날이 아직 없음 (예보 수집 다음 날부터 가능)")
    else:
        print("  검증5 건너뜀: 단기예보 기록 없음")

    # ── 그래프 ───────────────────────────────────────────────
    set_korean_font()
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.5))
    daily = df.groupby("date")[["ffdri", "slip_index", "rain_24h"]].mean().reset_index()   # 21개 산 평균
    x = pd.to_datetime(daily["date"])
    ax[0].bar(x, daily["rain_24h"], color="#7aa6d6", label="강수(mm)")
    ax0b = ax[0].twinx()                                                     # 오른쪽 y축
    ax0b.plot(x, daily["ffdri"], color="#e6862a", label="산불지수(낙엽 반영)")
    ax0b.plot(x, daily["slip_index"], color="#5a3e9b", label="미끄러움 지수")
    ax0b.legend(loc="upper left", fontsize=8)
    ax[0].set_title("21개 산 평균: 강수(막대)와 산불·미끄러움 지수(선)")
    ax[0].tick_params(axis="x", rotation=45)

    if len(c):
        ax[1].scatter(c["ffdri_base"], c["fire_index"], s=10, alpha=0.5)
        ax[1].plot([0, 100], [0, 100], ls="--", c="gray")
        ax[1].set_title(f"재계산 산불위험지수 vs 공식 (상관 {corr:.2f})")
    else:
        ax[1].set_title("공식 산불위험지수 자료 없음")
    ax[1].set_xlabel("우리 재계산 (낙엽 반영 전)")
    ax[1].set_ylabel("공식 산불위험지수")
    plt.tight_layout()
    plt.savefig(OUTPUTS / "검증_그래프.png", dpi=150)
    plt.close()
    print("  [그림] outputs/검증_그래프.png")


if __name__ == "__main__":
    validate()
