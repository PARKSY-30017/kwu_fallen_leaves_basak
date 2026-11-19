"""
================================================================
s2_notice.py  |  [2단계] 구청 공지 크롤링 (하루 1회)
================================================================
[목적]       노원구청 등 공지 "목록 페이지"에서 제목을 모아,
             등산로 통제·입산 통제·산불·낙엽 관련 공지만 골라 기록한다.
             → 앱에서 "통제 공지 있음" 표시에 사용
[입력]       config.NOTICE_PAGES (주소, 제목 링크 패턴), config.NOTICE_KEYWORDS
             지금 넣어 둔 곳: 노원구 공지사항·고시공고·통제구간 안내, 서울시 공원 소식·산지방재 소식,
                              서울시 공원 공지 RSS
[출력]       data/log/notice_log.csv
             site | title | url | posted_date | keywords | mountain_id | collected_at
[실행]       python src/s2_notice.py          ← 실제 수집
[참고 · 크롤링 예절]
             ① robots.txt 로 허용된 페이지인지 먼저 확인한다 (코드가 자동 확인).
             ② 목록 페이지만, 하루 1번만 요청한다. 본문은 저장하지 않는다 (제목·링크·날짜만).
             ③ 제목을 못 찾으면 그 페이지 HTML 을 data/log/notice_raw/ 에 저장한다.

[새로 쓰는 도구: BeautifulSoup 한 줄 요약]
  BeautifulSoup(html, "html.parser")  → 웹페이지 글자를 '태그 구조'로 바꿈
  soup.find_all("a")                  → <a>(링크) 태그를 전부 리스트로
  a.get("href")                       → 링크 주소
  tag.get_text(strip=True)            → 태그 안의 글자만 꺼냄

[전체 흐름]
  STEP 1. robots.txt 확인
  STEP 2. 목록 페이지 요청
  STEP 3. 제목 링크 찾기 → 제목, 링크, 날짜
  STEP 4. 키워드가 들어 있는 제목만 남기기 + 어느 산 이야기인지 표시
  STEP 5. 로그에 이어 붙이기 (같은 제목은 한 번만)
"""
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser
import pandas as pd
import requests
from bs4 import BeautifulSoup
from config import NOTICE_PAGES, NOTICE_KEYWORDS, NOTICE_EXCLUDE, MOUNTAINS, LOG
from utils import append_log

LOG_PATH = LOG / "notice_log.csv"
RAW_DIR = LOG / "notice_raw"
HEADERS = {"User-Agent": "Mozilla/5.0 (student project; leaf safety; once a day)"}
DATE_PATTERN = re.compile(r"20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}")    # 2026.11.10 / 2026-11-10


def allowed_by_robots(url):
    """STEP 1. robots.txt 가 이 주소 수집을 허용하는지 확인."""
    root = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    rp = RobotFileParser()
    rp.set_url(root + "/robots.txt")
    try:
        rp.read()
    except Exception:
        print("  - robots.txt 를 읽지 못함 → 조심스럽게 진행 (목록 1회만)")
        return True
    return rp.can_fetch(HEADERS["User-Agent"], url)


def row_date(tag):
    """제목 링크가 들어 있는 줄(tr/li/div)에서 날짜(2026.11.10 / 2026-11-10)를 찾는다."""
    for parent in tag.parents:                                  # 링크의 바깥 태그를 차례로 올라가며
        if parent.name in ("tr", "li", "article", "dl"):
            found = DATE_PATTERN.search(parent.get_text(" ", strip=True))
            if found:
                return found.group().replace(".", "-").replace("/", "-")
            break
    return ""


def parse_rss(xml):
    """
    RSS 피드 → [{title, url, posted_date}, ...]
    RSS 는 기계가 읽으라고 만든 형식이라 <item> 안에 <title>, <link>, <pubDate> 가 정해져 있다.
    """
    import warnings
    from bs4 import XMLParsedAsHTMLWarning
    from email.utils import parsedate_to_datetime                 # 'Tue, 10 Nov 2026 09:00:00 +0900' 읽기
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)   # 추가 설치 없이 기본 파서로 읽기
    soup = BeautifulSoup(xml, "html.parser")
    results = []
    for item in soup.find_all("item"):
        title = item.find("title").get_text(strip=True) if item.find("title") else ""
        link_tag = item.find("link")
        link = (link_tag.get_text(strip=True) or str(link_tag.next_sibling or "").strip()) if link_tag else ""
        date = ""
        if item.find("pubdate"):                                    # html.parser 는 태그 이름을 소문자로 바꿈
            try:
                date = parsedate_to_datetime(item.find("pubdate").get_text(strip=True)).strftime("%Y-%m-%d")
            except (TypeError, ValueError):
                date = ""
        if title:
            results.append({"title": title, "url": link, "posted_date": date})
    return results


def parse_list(html, page):
    """
    STEP 3. 목록 HTML → [{title, url, posted_date}, ...]
      방법 1: 주소가 link_pattern 과 맞는 <a> 를 제목으로 본다.
      방법 2: 하나도 못 찾으면, 표(tbody) 의 각 줄에서 가장 긴 링크 글자를 제목으로 본다.
    """
    soup = BeautifulSoup(html, "html.parser")
    pattern = re.compile(page.get("link_pattern", r"$^"))
    links = [a for a in soup.find_all("a") if pattern.search(a.get("href", "") + a.get("onclick", ""))]

    if not links:                                               # 방법 2
        for tr in soup.select("tbody tr"):
            cands = [a for a in tr.find_all("a") if a.get_text(strip=True)]
            if cands:
                links.append(max(cands, key=lambda a: len(a.get_text(strip=True))))

    results, seen = [], set()
    for a in links:
        title = " ".join(a.get_text(" ", strip=True).split())   # 줄바꿈·여러 칸 공백 정리
        if len(title) < 4 or len(title) > 80 or title in seen:  # 너무 짧은(‘더보기’)·긴(본문 요약) 글자, 중복 제외
            continue
        seen.add(title)
        href = a.get("href", "")
        if href.startswith(("#", "javascript")):                # 주소가 onclick 안에 숨어 있는 경우
            hidden = re.search(r"['\"]([^'\"]*(?:\.do|/)[^'\"]*)['\"]", a.get("onclick", ""))
            href = hidden.group(1) if hidden else ""
        results.append({"title": title, "url": urljoin(page["url"], href),
                        "posted_date": row_date(a)})
    return results


def filter_notices(items, site, area="서울"):
    """
    STEP 4. 키워드가 있는 제목만 남기고(제외 단어가 있으면 버림), 어느 산 공지인지 표시.
      · 제목에 산 이름이 있으면 → 그 산
      · 없으면 → 구청 공지는 그 자치구의 산 전부, 서울시 공지는 연결하지 않음(빈칸)
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    rows = []
    for it in items:
        hits = [k for k in NOTICE_KEYWORDS if k in it["title"]]   # 9주차: 문자열 검색
        if not hits or any(x in it["title"] for x in NOTICE_EXCLUDE):
            continue
        # 제목에 21개 산 이름 중 하나가 있으면 그 산 공지로 본다.
        # ⚠ "남산", "안산" 처럼 짧은 이름은 "안산시" 같은 다른 단어에도 걸릴 수 있다
        mids = [mid for mid, info in MOUNTAINS.items() if info["name"] in it["title"]]
        area_ids = [mid for mid, info in MOUNTAINS.items() if info["fire_area"] == area]
        rows.append({"site": site, **it, "keywords": ",".join(hits),
                     "mountain_id": ",".join(mids or area_ids),
                     "collected_at": now})
    return rows


def collect():
    rows = []
    for page in NOTICE_PAGES:
        print(f"  - {page['site']}: {page['url']}")
        if not allowed_by_robots(page["url"]):
            print("    ⚠ robots.txt 가 허용하지 않아 건너뜀")
            continue
        try:
            res = requests.get(page["url"], headers=HEADERS, timeout=15)   # STEP 2
            res.raise_for_status()
        except Exception as e:
            print(f"    ⚠ 요청 실패: {e}")
            continue
        items = parse_rss(res.text) if page.get("rss") else parse_list(res.text, page)
        print(f"    제목 {len(items)}개 찾음  예) {[i['title'][:25] for i in items[:2]]}")
        if not items:                                       # 원인 확인용으로 HTML 저장
            RAW_DIR.mkdir(parents=True, exist_ok=True)
            out = RAW_DIR / f"{page['site']}.html"
            out.write_text(res.text, encoding="utf-8")
            print(f"    ⚠ 제목을 못 찾음 → {out} 를 확인 (link_pattern 수정 필요)")
        rows += filter_notices(items, page["site"], page.get("area", "서울"))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    print("[2단계] 공지 크롤링")
    df = collect()
    print(df[["title", "keywords", "mountain_id"]] if len(df) else "  관련 공지 없음")
    append_log(df, LOG_PATH, ["site", "title"])
