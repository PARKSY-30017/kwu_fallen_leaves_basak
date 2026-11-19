"""
================================================================
s5_rescue_collect.py  |  [2단계 · 검증용] 경기도 구조활동(산악사고) 수집
================================================================
[목적]       경기도 119 구조 출동 기록에서 "우리 산의 경기 쪽 동네 × 산 × 산악·추락 사고"만 골라
             날짜별로 기록한다. → 5단계에서 미끄럼 점수·낙엽 시기와 비교 (검증7)
[입력]       keys/gg_key.txt (경기데이터드림 인증키)
             config.RESCUE_AREAS (동네 → 산), RESCUE_PLACE, RESCUE_CAUSES
[출력]       data/log/rescue_log.csv
             mountain_id | date | time | weekday | sigun | emd | li | place2 | place3 | cause | year
[실행]       python src/s5_rescue_collect.py          ← 연 1회 갱신 자료라 한 번만 받으면 됨
[참고]       · 자료는 1년에 한 번 갱신된다 (2026-11 기준 2025년 자료). 2026년 자료는 내년에 올라옴.
             · 파일 다운로드본(구조활동현황(2025).csv)에는 출동 '날짜' 열이 없어서 API 로 받는다.
             · 한 번에 최대 1,000줄 → 페이지를 넘겨 가며 시군마다 전부 받는다.

[전체 흐름]
  STEP 1. 시군마다 API 요청 (페이지 넘기기)
  STEP 2. 사고장소 = 산, 사고원인 = 산악·추락 만 남기기
  STEP 3. (시군, 읍면동) → 산 ID 붙이기 (목록에 없는 동네는 버림)
  STEP 4. 저장
"""
import time
import pandas as pd
import requests
from config import LOG, GG_KEY_FILE, GG_RESCUE_URL, RESCUE_AREAS, RESCUE_PLACE, RESCUE_CAUSES
from utils import read_key, save_and_check, safe_err

LOG_PATH = LOG / "rescue_log.csv"


def fetch_sigun(key, sigun):
    """STEP 1. 시군 하나의 구조 출동 기록 전부 (1,000줄씩)."""
    rows, page = [], 1
    while True:
        params = {"KEY": key, "Type": "json", "pIndex": page, "pSize": 1000, "SIGUN_NM": sigun}
        try:
            data = requests.get(GG_RESCUE_URL, params=params, timeout=30).json()
        except Exception as e:
            print(f"  ⚠ {sigun} {page}쪽 요청 실패: {safe_err(e)}")
            break
        if "RescueAction" not in data:                     # 오류 응답: {"RESULT": {"CODE": ..., "MESSAGE": ...}}
            res = data.get("RESULT", {})
            if res.get("CODE") != "INFO-200":              # INFO-200 = 자료 없음 (마지막 쪽 다음)
                print(f"  ⚠ {sigun}: {res.get('CODE')} {res.get('MESSAGE')}")
            break
        head, body = data["RescueAction"][0]["head"], data["RescueAction"][1]["row"]
        total = head[0]["list_total_count"]
        rows += body
        if page * 1000 >= total:
            break
        page += 1
        time.sleep(0.2)
    print(f"  - {sigun}: 출동 {len(rows)}건")
    return rows


def collect(key):
    siguns = sorted({s for s, _ in RESCUE_AREAS})
    raw = pd.DataFrame([r for s in siguns for r in fetch_sigun(key, s)])
    if raw.empty:
        return raw
    m = raw[(raw["ACDNT_PLC_DIV_NM"] == RESCUE_PLACE) & raw["ACDNT_CAUSE_DIV_NM"].isin(RESCUE_CAUSES)].copy()   # STEP 2
    m["mountain_id"] = [RESCUE_AREAS.get((s, e)) for s, e in zip(m["SIGUN_NM"], m["OCCUR_PLC_EMD_NM"])]          # STEP 3
    m = m.dropna(subset=["mountain_id"])
    out = pd.DataFrame({
        "mountain_id": m["mountain_id"], "date": pd.to_datetime(m["GOUT_YMD"]).dt.strftime("%Y-%m-%d"),
        "time": m["GOUT_TM"], "weekday": m["WDAY"], "sigun": m["SIGUN_NM"], "emd": m["OCCUR_PLC_EMD_NM"],
        "li": m["OCCUR_PLC_LI_NM"], "place2": m["TEMP_CONT01"], "place3": m["TEMP_CONT02"],
        "cause": m["ACDNT_CAUSE_DIV_NM"], "year": m["SUM_YY"]})
    return out.sort_values(["date", "time"]).reset_index(drop=True)


if __name__ == "__main__":
    print("[2단계 · 검증용] 경기도 구조활동(산악사고) 수집")
    df = collect(read_key(GG_KEY_FILE))
    if df.empty:
        print("  ⚠ 받은 자료가 없습니다 (키·인터넷 확인)")
    else:
        save_and_check(df, LOG_PATH)
        print(df.groupby("mountain_id").size().to_string())
        print(f"  기간: {df['date'].min()} ~ {df['date'].max()}")
