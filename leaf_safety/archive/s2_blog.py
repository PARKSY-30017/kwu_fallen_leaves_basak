"""
================================================================
s2_blog.py  |  [2단계 · 보조] 네이버 블로그 산행 후기 수집
================================================================
[목적]       산마다 "산이름 + 낙엽 등산"으로 블로그 글을 검색해서, 작성일별로
             '미끄러웠다'(젖음 쪽) / '바스락거렸다'(마름 쪽) 표현이 몇 번 나왔는지 센다.
             → 우리 미끄럼·건조 판단과 실제 등산객 경험을 비교하는 "보조 검증 자료"
[입력]       keys/naver_key.txt (1줄 = Client ID, 2줄 = Client Secret)
             config.BLOG_QUERY_WORD, BLOG_QUERY_OVERRIDE, BLOG_WET_WORDS, BLOG_DRY_WORDS
[출력]       data/log/blog_log.csv
             mountain_id | post_date | title | link | wet_hit | dry_hit | collected_at
[실행]       python src/s2_blog.py      ← run_daily.sh 가 하루 1번 실행
[참고]       ① 공식 API(NAVER API HUB 방식, config.NAVER_API 로 예전 방식 선택 가능).
                21개 산 × 최대 10페이지 = 하루 210회 이하라 무료 한도 안이다.
             ② 본문 전체는 저장하지 않는다. 제목·링크·작성일과 '표현이 있었는지'만 기록한다.
             ③ 작성일 ≠ 등산한 날일 수 있고, 큰 산에 글이 몰린다 → 발표에서 한계로 밝힐 것.

[전체 흐름]
  STEP 1. 키 읽기
  STEP 2. 산마다 최신순으로 100개씩 검색 (START_DATE 이전 글이 나오면 멈춤)
  STEP 3. 제목·요약에서 <b> 같은 태그 지우고, 젖음/마름 표현 찾기
  STEP 4. 로그에 이어 붙이기 (같은 링크는 한 번만)
"""
import re
from datetime import datetime
import pandas as pd
import requests
from config import (MASTER, LOG, NAVER_KEY_FILE, NAVER_API, NAVER_ENDPOINTS, BLOG_QUERY_WORD,
                    BLOG_QUERY_OVERRIDE, BLOG_WET_WORDS, BLOG_DRY_WORDS, START_DATE, ENCODING)
from utils import append_log, safe_err

LOG_PATH = LOG / "blog_log.csv"
API = NAVER_ENDPOINTS[NAVER_API]          # 주소와 헤더 이름 (HUB / 예전 개발자센터)
TAG = re.compile(r"<[^>]+>")            # <b>낙엽</b> 같은 HTML 태그


def read_naver_key():
    """STEP 1. naver_key.txt 에서 (ID, Secret) 두 줄을 읽는다."""
    try:
        with open(NAVER_KEY_FILE, encoding="utf-8-sig") as f:
            lines = [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        raise SystemExit(f"[키 없음] {NAVER_KEY_FILE}\n1줄에 Client ID, 2줄에 Client Secret 을 넣으세요.")
    if len(lines) < 2:
        raise SystemExit(f"[키 부족] {NAVER_KEY_FILE} 에 2줄(ID, Secret)이 필요합니다.")
    return lines[0], lines[1]


def search(query, headers, start):
    """네이버 블로그 검색 1페이지(최대 100개). 실패하면 빈 리스트."""
    params = {"query": query, "display": 100, "start": start, "sort": "date"}   # sort=date: 최신순
    try:
        res = requests.get(API["url"], headers=headers, params=params, timeout=10)
        data = res.json()
    except Exception as e:
        print(f"    요청 실패 ({query}, {start}): {safe_err(e)}")
        return []
    if "errorMessage" in data or "error" in data:              # 예전 방식 / HUB 방식 오류
        print(f"    네이버 오류: {data.get('errorMessage') or data.get('error')}")
        return []
    return data.get("items", [])


def collect():
    client_id, secret = read_naver_key()
    headers = {API["id_header"]: client_id, API["secret_header"]: secret}
    master = pd.read_csv(MASTER / "mountain_master.csv", encoding=ENCODING)
    start_day = START_DATE.replace("-", "")              # '20261001' (postdate 와 같은 모양)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    rows = []
    for _, m in master.iterrows():
        mid = m["mountain_id"]
        query = BLOG_QUERY_OVERRIDE.get(mid, f"{m['mountain_name']} {BLOG_QUERY_WORD}")
        count = 0
        # STEP 2. 1, 101, 201 ... 901 번째 글까지 (API 한도 1000)
        for start in range(1, 1000, 100):
            items = search(query, headers, start)
            for it in items:
                if it.get("postdate", "") < start_day:   # 수집 기간보다 오래된 글
                    continue
                # STEP 3. 태그 지우기 → 표현 찾기
                text = TAG.sub("", it.get("title", "") + " " + it.get("description", ""))
                rows.append({
                    "mountain_id": mid,
                    "post_date": f"{it['postdate'][:4]}-{it['postdate'][4:6]}-{it['postdate'][6:]}",
                    "title": TAG.sub("", it.get("title", "")),
                    "link": it.get("link", ""),
                    "wet_hit": int(any(w in text for w in BLOG_WET_WORDS)),
                    "dry_hit": int(any(w in text for w in BLOG_DRY_WORDS)),
                    "collected_at": now,
                })
                count += 1
            # 마지막 글이 수집 기간보다 오래됐거나 결과가 100개 미만이면 더 볼 필요 없음
            if len(items) < 100 or items[-1].get("postdate", "") < start_day:
                break
        print(f"  - {m['mountain_name']}: '{query}' → {count}개")
    return pd.DataFrame(rows)


if __name__ == "__main__":
    print("[2단계] 블로그 산행 후기 수집")
    df = collect()
    append_log(df, LOG_PATH, ["mountain_id", "link"])     # 같은 글은 한 번만
