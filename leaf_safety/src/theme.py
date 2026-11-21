"""
theme.py | 앱 화면 꾸미기 (색 · 글꼴 · 위험 눈금 막대)
app.py 에서 import 해서 쓴다. 숫자 계산은 없고 HTML/CSS 만 만든다.

디자인 기준 (발표 화면 = 프로젝터로 멀리서 읽는 화면)
  · 색: 안개 낀 아침 산 (옅은 회녹색 바탕) + 소나무 잉크색 글자 + 낙엽 황토색 포인트
  · 위험 단계 색은 지도 · 막대 · 표에서 모두 같은 4색
  · 핵심 장치: 0~100 위험 눈금 막대. 단계 구간 폭 = 실제 등급 기준값(25/50/75, 51/66/86)
"""
import html

INK, BARK, MIST, LINE, LEAF = "#1E2B24", "#6B4A2F", "#EEF2EE", "#CBD5CB", "#B9781F"

# 위험 단계 색 (R, G, B) — 지도 색도 여기서 가져간다
RISK_RGB = {"낮음": (78, 143, 99), "보통": (216, 169, 59), "다소높음": (216, 169, 59),
            "높음": (215, 112, 47), "매우높음": (168, 50, 42)}
NO_DATA_RGB = (150, 150, 150)


def hex_color(level):
    r, g, b = RISK_RGB.get(level, NO_DATA_RGB)
    return f"#{r:02x}{g:02x}{b:02x}"


def bands_from_config(bands):
    """config 의 [(기준값, 이름), …] (큰 값부터) → [(시작, 끝, 이름), …] (0~100, 작은 값부터)."""
    rows = sorted(((max(lo, 0), name) for lo, name in bands))
    return [(lo, rows[i + 1][0] if i + 1 < len(rows) else 100, name) for i, (lo, name) in enumerate(rows)]


CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;600;700&display=swap');
.stApp, .stApp *:not([data-testid="stIconMaterial"]):not(.material-symbols-rounded) {{
  font-family: 'IBM Plex Sans KR', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif;
}}
.stApp {{ background: {MIST}; color: {INK}; }}
[data-testid="stSidebar"] {{ background: #E2E8E1; border-right: 1px solid {LINE}; }}
[data-testid="stMainBlockContainer"], .block-container {{ padding-top: 2rem; max-width: 1400px; }}
h1, h2, h3 {{ color: {INK}; letter-spacing: -0.01em; }}
h3 {{ font-size: 1.25rem !important; font-weight: 600 !important; margin-top: 1.6rem !important; }}
[data-testid="stMetricLabel"] p {{ font-size: 0.95rem; color: {BARK}; }}
[data-testid="stMetricValue"] {{ font-size: 1.6rem; font-weight: 600; color: {INK}; }}
[data-testid="stCaptionContainer"] {{ color: #56645B; }}
.num {{ font-variant-numeric: tabular-nums; }}

/* 맨 위 제목 줄 */
.hero-head {{ display:flex; align-items:baseline; gap:1rem; flex-wrap:wrap; margin-bottom:1.4rem; }}
.hero-head h1 {{ font-size: 2.6rem; font-weight: 700; margin:0; padding:0; line-height:1.15; }}
.hero-head .date {{ font-size: 1.15rem; color: {BARK}; }}
.hero-head .where {{ font-size: 1rem; color: #56645B; flex-basis:100%; }}

/* 위험 눈금 막대 */
.gauge {{ margin: 0 0 1.6rem 0; }}
.gauge .label {{ font-size: 1.05rem; font-weight: 600; color: {BARK}; margin-bottom: .2rem; }}
.gauge .value {{ display:flex; align-items:baseline; gap:.6rem; margin-bottom:.5rem; }}
.gauge .big {{ font-size: 3.6rem; font-weight: 700; line-height: 1; }}
.gauge .lv {{ font-size: 1.5rem; font-weight: 700; }}
.gauge .out {{ font-size: 1rem; color: #56645B; }}
.track {{ position: relative; display:flex; height: 18px; border-radius: 9px; overflow: visible; }}
.track .seg {{ height:100%; opacity:.28; }}
.track .seg:first-child {{ border-radius: 9px 0 0 9px; }}
.track .seg:last-child {{ border-radius: 0 9px 9px 0; }}
.track .seg.on {{ opacity: 1; }}
.track .pin {{ position:absolute; top:-7px; width:4px; height:32px; background:{INK}; border-radius:2px;
               transform: translateX(-2px); }}
.track .dot {{ position:absolute; top:3px; width:12px; height:12px; border-radius:50%;
               border:2px solid #fff; transform: translateX(-6px); }}
.ticks {{ position:relative; height: 1.3rem; font-size: .8rem; color:#56645B; }}
.ticks span {{ position:absolute; transform: translateX(-50%); top:.25rem; }}
.gauge .note {{ font-size: 1rem; color: {INK}; margin-top:.2rem; }}

/* 보조 사실 줄 */
.facts {{ display:flex; flex-wrap:wrap; gap: 0; border-top:1px solid {LINE}; border-bottom:1px solid {LINE};
          margin: .4rem 0 1rem 0; }}
.facts > div {{ flex: 1 1 200px; padding: .8rem 1.2rem .8rem 0; }}
.facts > div + div {{ border-left:1px solid {LINE}; padding-left:1.2rem; }}
.facts .k {{ font-size: .9rem; color: {BARK}; }}
.facts .v {{ font-size: 1.25rem; font-weight: 600; }}
.facts .s {{ font-size: .9rem; color:#56645B; }}
</style>
"""

PRESENT_CSS = """
<style>
[data-testid="stToolbar"], [data-testid="stDecoration"], #MainMenu, footer { display:none !important; }
[data-testid="stHeader"] { background: transparent; }   /* 헤더는 남겨 둠: 접은 왼쪽 메뉴를 다시 여는 버튼이 여기 있음 */
html { font-size: 18px; }
</style>
"""


def esc(t):
    return html.escape(str(t))


def head(title, date, where):
    return (f"<div class='hero-head'><h1>{esc(title)}</h1><span class='date'>{esc(date)}</span>"
            f"<span class='where'>{esc(where)}</span></div>")


def _track(bands, active=None, marks=""):
    segs = "".join(f"<div class='seg{' on' if name == active else ''}' "
                   f"style='width:{hi - lo}%;background:{hex_color(name)}' title='{esc(name)} {lo:g}~{hi:g}'></div>"
                   for lo, hi, name in bands)
    ticks = "".join(f"<span style='left:{lo}%'>{lo:g}</span>" for lo, _, _ in bands[1:])
    return f"<div class='track'>{segs}{marks}</div><div class='ticks'>{ticks}</div>"


def gauge(label, value, level, bands, note=""):
    """산 하나: 큰 숫자 + 단계 + 0~100 눈금 막대(지금 값 위치에 세로 핀)."""
    if value is None or value != value:            # 빈 값
        return (f"<div class='gauge'><div class='label'>{esc(label)}</div>"
                f"<div class='value'><span class='big'>-</span><span class='out'>자료 없음</span></div>"
                f"{_track(bands)}<div class='note'>{esc(note)}</div></div>")
    pos = min(max(value, 0), 100)
    pin = f"<div class='pin' style='left:{pos}%'></div>"
    return (f"<div class='gauge'><div class='label'>{esc(label)}</div>"
            f"<div class='value'><span class='big num'>{value:.0f}</span>"
            f"<span class='lv' style='color:{hex_color(level)}'>{esc(level)}</span><span class='out'>/ 100</span></div>"
            f"{_track(bands, level, pin)}<div class='note'>{esc(note)}</div></div>")


def gauge_many(label, items, bands, note=""):
    """여러 산: 같은 눈금 막대 위에 산마다 점 하나 (마우스를 올리면 산 이름과 값)."""
    dots = "".join(f"<div class='dot' style='left:{min(max(v, 0), 100)}%;background:{hex_color(lv)}' "
                   f"title='{esc(n)} {v:.0f} {esc(lv)}'></div>" for n, v, lv in items if v == v)
    return (f"<div class='gauge'><div class='label'>{esc(label)}</div>"
            f"{_track(bands, None, dots)}<div class='note'>{note}</div></div>")


def facts(items):
    """보조 사실 칸들: [(이름, 값, 설명), …] → 세로선으로 나뉜 한 줄."""
    cells = "".join(f"<div><div class='k'>{esc(k)}</div><div class='v'>{v}</div><div class='s'>{esc(s)}</div></div>"
                    for k, v, s in items)
    return f"<div class='facts'>{cells}</div>"


def level_word(level):
    """단계 이름을 그 색으로."""
    return f"<span style='color:{hex_color(level)}'>{esc(level)}</span>"
