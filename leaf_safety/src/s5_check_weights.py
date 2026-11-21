"""
s5_check_weights.py | [5단계] 가중치 민감도: 팀이 정한 가중치를 바꾸면 등급이 얼마나 바뀌나
[입력]  data/processed/mountain_daily.csv (4단계 결과)
[출력]  outputs/민감도_산불_낙엽가중치.csv, outputs/민감도_미끄러움_가중치.csv
[실행]  python src/s5_check_weights.py

저장된 열(ffdri_base, day_weight, lmi, slip_wet, leaf_index, slip_slope)은 그대로 두고 가중치만 바꿔 다시 계산한다.
'등급 바뀜' = 지금 config 설정과 등급이 다른 산·날짜 비율(%).
"""
import numpy as np
import pandas as pd
from config import PROCESSED, OUTPUTS, ENCODING, FIRE_W, FIRE_BANDS, SLIP_BANDS, SLIP_W_WET

def level(values, bands):
    return values.apply(lambda v: next(name for top, name in bands if v >= top))

def fire_table(d):
    core = d["ffdri_base"] / d["day_weight"]                     # 일가중치 곱하기 전 공식 부분
    now = level(np.minimum((core + FIRE_W["lmi"] * d["lmi"]) * d["day_weight"], 100), FIRE_BANDS)
    rows = []
    for w in [0, 0.5, 1.0, 1.5, 2.0, 3.0]:
        score = np.minimum((core + w * d["lmi"]) * d["day_weight"], 100)
        lv = level(score, FIRE_BANDS)
        rows.append({"낙엽가중치": w, "평균점수": round(score.mean(), 1), "등급바뀜_%": round((lv != now).mean() * 100, 1),
                     "높음이상_건": int(lv.isin(["높음", "매우높음"]).sum())})
    return pd.DataFrame(rows)

def slip_table(d):
    wet, leaf, slope = d["slip_wet"].fillna(0), d["leaf_index"].fillna(0), d["slip_slope"].fillna(0)
    now = level(100 * (SLIP_W_WET * wet + (1 - SLIP_W_WET) * leaf) * (0.5 + 0.5 * slope), SLIP_BANDS)
    rows = []
    for a in [0.4, 0.5, 0.6, 0.7, 0.8]:                           # 습윤 가중치 (낙엽 = 1 − a)
        for floor in [0.3, 0.5, 0.7]:                             # 경사 하한
            score = 100 * (a * wet + (1 - a) * leaf) * (floor + (1 - floor) * slope)
            lv = level(score, SLIP_BANDS)
            rows.append({"습윤": a, "낙엽": round(1 - a, 1), "경사하한": floor, "평균": round(score.mean(), 1),
                         "등급바뀜_%": round((lv != now).mean() * 100, 1),
                         "높음이상_%": round(lv.isin(["높음", "매우높음"]).mean() * 100, 1)})
    return pd.DataFrame(rows)

if __name__ == "__main__":
    d = pd.read_csv(PROCESSED / "mountain_daily.csv", encoding=ENCODING).dropna(subset=["ffdri_base", "day_weight"])
    print(f"[민감도] {d['date'].min()} ~ {d['date'].max()}, {len(d)}개 산·날짜")
    f, s = fire_table(d), slip_table(d)
    print(f.to_string(index=False)); print(s.to_string(index=False))
    f.to_csv(OUTPUTS / "민감도_산불_낙엽가중치.csv", index=False, encoding=ENCODING)
    s.to_csv(OUTPUTS / "민감도_미끄러움_가중치.csv", index=False, encoding=ENCODING)
