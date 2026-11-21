"""
app.py | [6단계] Streamlit 웹 화면
[입력]  data/processed/mountain_daily.csv (오늘까지), mountain_forecast.csv (내일·모레)
        data/master/ 산 경계 · 임상도 조각 · 등산로 (지도)
[실행]  python3 -m streamlit run src/app.py   (끄기: 터미널에서 Ctrl+C)

화면 구성
  ① 왼쪽 메뉴: 자치구 · 산(전체 또는 산 하나) · 날짜
  ② 위험 눈금 막대: 미끄러움 · 산불(낙엽 반영)  + 낙엽 축적 / 강수 / 공식 산불예보 / 내일·모레 예상
     (색·글꼴·막대 모양은 theme.py, 왼쪽 메뉴 '발표 모드'를 켜면 글자가 커지고 기본 메뉴가 숨겨짐)
  ③ 추이 그래프 · 21개 산 비교 표
  ④ 지도: 산 색 = 위험 단계, 숲 종류(침엽·활엽·혼효), 등산로(이름·활엽수림 구간 빨강)
  ⑤ 데이터 출처와 한계
"""
import json
import pandas as pd
import pydeck as pdk
import streamlit as st
import importlib
import config
importlib.reload(config)          # config.py 를 고친 뒤 앱을 껐다 켜지 않아도 새 설정을 읽게
from config import (PROCESSED, MASTER, SEOUL_PIECES_V1, FOREST_PIECES_FILE, TRAILS_FILE, TRAILS_BROADLEAF_FILE, ENCODING,
                    SLIP_RAIN_MIN_HOURS, SLIP_BANDS, FIRE_BANDS)
import theme
importlib.reload(theme)

st.set_page_config(page_title="낙엽길 안전예보", page_icon="🍂", layout="wide")
# 등급 → 아이콘, 지도 색 (R, G, B, 투명도). 산불은 공식 등급 이름, 미끄러움은 낮음/보통/높음/매우높음
LEVEL_ICON = {"낮음": "🟢", "보통": "🟡", "다소높음": "🟡", "높음": "🟠", "매우높음": "🔴", "자료없음": "⚪"}
LEVEL_COLOR = {k: list(v) + [200] for k, v in theme.RISK_RGB.items()}   # 막대·지도 같은 색
NO_DATA_COLOR = list(theme.NO_DATA_RGB) + [120]
SLIP_SCALE, FIRE_SCALE = theme.bands_from_config(SLIP_BANDS), theme.bands_from_config(FIRE_BANDS)
LEAF_ICON = {"높음": "🍂🍂", "보통": "🍂", "낮음": "🍃", "축적 기간 아님": "—", "자료없음": "⚪"}


def level_color(level):
    return list(LEVEL_COLOR.get(level, NO_DATA_COLOR))


def num(v, fmt, unit=""):
    """빈 값이면 '-', 아니면 형식에 맞춘 글자."""
    return "-" if pd.isna(v) else f"{v:{fmt}}{unit}"


@st.cache_data                   # version(경계 파일 수정 시각)이 바뀌면 다시 읽음
def load_shapes(version):
    """
    산 경계 도형을 지도용 GeoJSON 으로 읽는다.
      · 산 경계(mountain_boundary.gpkg)가 없으면 서울 임상도 조각을 산별로 합쳐서 대신 씀
      · 도형을 20m 단위로 단순하게 만들어 화면이 가볍게 뜨도록 한다
    """
    import geopandas as gpd
    path = MASTER / "mountain_boundary.gpkg"
    gdf = gpd.read_file(path if path.exists() else SEOUL_PIECES_V1).to_crs(5179)
    gdf = gdf.dissolve(by="mountain_id").reset_index()[["mountain_id", "geometry"]]
    gdf["geometry"] = gdf.simplify(20)
    return json.loads(gdf.to_crs(4326).to_json())       # 위도·경도 GeoJSON (딕셔너리)


def clean(v):
    """빈 값·'nan'·0 은 빈 글자로."""
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ("", "nan", "None", "0", "0.0"):
        return ""
    return str(v).strip()


@st.cache_data
def load_trails(version):
    """
    등산로 선(GeoJSON)을 읽어 정리한다.
      · by_mountain : 산 ID → 그 산의 등산로 선 목록 (마우스를 올리면 구간 이름·난이도·시간·위험 요소)
      · labels      : 산 ID → 이름 표시 위치 목록 (같은 구간 이름은 가장 긴 선의 가운데에 한 번만)
    """
    from shapely.geometry import shape
    if not TRAILS_FILE.exists():
        return {}, {}
    with open(TRAILS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    by_mountain, best = {}, {}
    for feat in data["features"]:
        p = feat["properties"]
        sect, peak = clean(p.get("PMNTN_NM")), clean(p.get("MNTN_NM")).replace("_", " ")
        up, down = clean(p.get("PMNTN_UPPL")), clean(p.get("PMNTN_GODN"))
        main = clean(p.get("PMNTN_MAIN"))
        times = " · ".join(t for t in [f"오르막 약 {float(up):.0f}분" if up else "", f"내리막 약 {float(down):.0f}분" if down else ""] if t)
        small = {"type": "Feature", "geometry": feat["geometry"],
                 "properties": {"mountain_id": p["mountain_id"],
                                "name": f"🥾 {sect or '이름 없는 구간'}" + (f"  ({peak})" if peak else ""),
                                "t_slip": "", "t_fire": "",
                                "t_leaf": f"난이도 {clean(p.get('PMNTN_DFFL')) or '-'} · 노면 {clean(p.get('PMNTN_MTRQ')) or '-'} · {p['clipped_length_m']:.0f}m",
                                "t_ref": " · ".join(t for t in [times, f"주요 지점: {main}" if main else ""] if t),
                                "t_fc": ""}}
        by_mountain.setdefault(p["mountain_id"], []).append(small)
        if sect:                                           # 이름 표시 위치 후보: 구간마다 가장 긴 선
            key = (p["mountain_id"], sect)
            if key not in best or p["clipped_length_m"] > best[key][0]:
                mid = shape(feat["geometry"]).interpolate(0.5, normalized=True)
                best[key] = (p["clipped_length_m"], mid.x, mid.y)
    labels = {}
    for (mid_id, sect), (_, x, y) in best.items():
        labels.setdefault(mid_id, []).append({"text": sect, "lon": x, "lat": y})
    return by_mountain, labels


@st.cache_data
def load_trail_leaf(version):
    """등산로 중 활엽수림(낙엽이 쌓이는 숲)을 지나는 부분 → 산 ID 별 목록. 파일이 없으면 빈 딕셔너리."""
    if not TRAILS_BROADLEAF_FILE.exists():
        return {}
    with open(TRAILS_BROADLEAF_FILE, encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for feat in data["features"]:
        p = feat["properties"]
        out.setdefault(p["mountain_id"], []).append(
            {"type": "Feature", "geometry": feat["geometry"],
             "properties": {"mountain_id": p["mountain_id"], "sect": clean(p.get("PMNTN_NM")), "len": p["leaf_length_m"]}})
    return out


# 활엽수림 구간 색: 그 산의 위험 단계(지도 색 기준: 미끄러움 또는 산불)가 보통이면 빨강, 높음 이상이면 진한 빨강
LEAF_TRAIL_COLOR = {"매우높음": [140, 0, 0, 255], "높음": [140, 0, 0, 255],
                    "보통": [235, 35, 35, 255], "다소높음": [235, 35, 35, 255]}     # 낮음·자료없음은 표시 안 함


# 숲 종류별 지도 색 (임상도 FRTP_CD): 1 침엽수림 · 2 활엽수림 · 3 혼효림
FOREST_STYLE = {"1": ("침엽수림", [16, 82, 40, 215], "산불 임상지수 10점 · 잘 타는 숲"),
                "2": ("활엽수림", [235, 150, 35, 185], "산불 임상지수 2점 · 낙엽이 쌓이는 숲"),
                "3": ("혼효림", [140, 150, 55, 185], "산불 임상지수 3점")}


@st.cache_data
def load_forest(version):
    """
    임상도 조각을 산 × 숲 종류(침엽·활엽·혼효)별로 합쳐 지도용 GeoJSON 으로.
    v3(서울+경기)가 없으면 v1(서울). 도형을 10m 단위로 단순하게 만들어 가볍게.
    """
    import geopandas as gpd
    path = FOREST_PIECES_FILE if FOREST_PIECES_FILE.exists() else SEOUL_PIECES_V1
    g = gpd.read_file(path).to_crs(5179)
    g["FRTP_CD"] = g["FRTP_CD"].astype(str).str.strip()
    g = g[g["FRTP_CD"].isin(FOREST_STYLE)]
    g = g.dissolve(by=["mountain_id", "FRTP_CD"]).reset_index()[["mountain_id", "FRTP_CD", "geometry"]]
    g["geometry"] = g.simplify(10)
    g["name"] = g["FRTP_CD"].map(lambda c: FOREST_STYLE[c][0])
    g["t_leaf"] = g["FRTP_CD"].map(lambda c: FOREST_STYLE[c][2])
    g["color"] = g["FRTP_CD"].map(lambda c: FOREST_STYLE[c][1])
    return json.loads(g.to_crs(4326).to_json())


DAILY_PATH = PROCESSED / "mountain_daily.csv"
FORECAST_PATH = PROCESSED / "mountain_forecast.csv"


def file_version(path):
    """파일이 마지막으로 바뀐 시각. 이 값이 바뀌면 아래 load 함수들이 기억해 둔 표를 버리고 새로 읽는다."""
    return path.stat().st_mtime if path.exists() else 0


@st.cache_data
def load_forecast(version):
    return pd.read_csv(FORECAST_PATH, encoding=ENCODING) if FORECAST_PATH.exists() else None


@st.cache_data                   # version(파일 수정 시각)이 바뀔 때만 다시 읽음 → 매시간 갱신 즉시 반영
def load(version):
    df = pd.read_csv(DAILY_PATH, encoding=ENCODING)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    # 예전 코드로 만든 표에도 화면이 깨지지 않게, 새 열이 없으면 서울 값으로 채운다
    if "fire_grade_max" not in df.columns:
        df["fire_grade_max"] = df.get("fire_grade")
    for col in ["fire_area_gg", "fire_grade_gg"]:
        if col not in df.columns:
            df[col] = pd.NA
    return df


df = load(file_version(DAILY_PATH))

# ── ① 왼쪽 메뉴 ─────────────────────────────────────────────
st.markdown(theme.CSS, unsafe_allow_html=True)
st.sidebar.header("낙엽길 안전예보")
present = st.sidebar.toggle("발표 모드", value=True, help="글자를 키우고 Streamlit 기본 메뉴를 숨깁니다")
if present:
    st.markdown(theme.PRESENT_CSS, unsafe_allow_html=True)
gu = st.sidebar.selectbox("자치구", ["전체"] + sorted(df["fire_area"].dropna().unique()))
names = df if gu == "전체" else df[df["fire_area"] == gu]
ALL = "전체"
name_list = sorted(names["mountain_name"].unique())
want = st.query_params.get("산")                       # 주소 끝에 ?산=수락산 을 붙이면 그 산으로 바로 열림
options = [ALL] + name_list
name = st.sidebar.selectbox("산 선택", options, index=options.index(want) if want in options else 0)
is_all = name == ALL
mdf = (names if is_all else df[df["mountain_name"] == name]).sort_values("date")
dates = sorted(mdf["date"].unique())
day = st.sidebar.select_slider("날짜", options=dates, value=dates[-1])
today = mdf[mdf["date"] == day]                  # 그날 고른 범위(전체 또는 산 하나)의 줄들
row = today.iloc[0]                              # 산 하나를 골랐을 때 그 산의 한 줄


def fire_text(r):
    """공식 산불위험예보 한 줄: 서울 자치구 값, 경기까지 걸친 산은 경기 쪽 값도 함께."""
    if pd.isna(r.get("fire_grade_max")) and pd.isna(r.get("fire_grade")):
        return "자료없음"
    text = f"서울 {r['fire_area']} {r['fire_grade']}"
    if pd.notna(r.get("fire_grade_gg")):
        text += f", 경기 {str(r['fire_area_gg']).split(',')[0]} 등 {r['fire_grade_gg']}"
    return text


def high_note(level_col, levels):
    """높음 이상인 산 이름들 (지수 높은 순). 없으면 가장 높은 산 하나."""
    col = "slip_index" if level_col == "slip_level" else "ffdri"
    ranked = today.dropna(subset=[col]).sort_values(col, ascending=False)
    hit = ranked[ranked[level_col].isin(levels)]["mountain_name"].tolist()
    if hit:
        return f"높음 이상 {len(hit)}개 산: <b>{theme.esc(', '.join(hit))}</b>"
    if len(ranked):
        top = ranked.iloc[0]
        return f"높음 이상인 산 없음. 가장 높은 산은 <b>{theme.esc(top['mountain_name'])} {top[col]:.0f}점</b>"
    return "자료 없음"


fire_order = ["매우높음", "높음", "다소높음", "낮음"]
if is_all:
    # ── ② 전체 보기: 산마다 눈금 막대 위 점 하나 ─────────────────────
    area = "서울·경기 21개 산" if gu == "전체" else f"{gu} {today['mountain_id'].nunique()}개 산"
    st.markdown(theme.head(area, day, "산을 고르면 그 산의 자세한 값과 추이가 보입니다"), unsafe_allow_html=True)
    dots = lambda v, lv: list(zip(today["mountain_name"], today[v], today[lv]))
    g1, g2 = st.columns(2, gap="large")
    g1.markdown(theme.gauge_many("미끄러움", dots("slip_index", "slip_level"), SLIP_SCALE,
                                 high_note("slip_level", ["높음", "매우높음"])),
                unsafe_allow_html=True)
    g2.markdown(theme.gauge_many("산불 (낙엽 반영)", dots("ffdri", "ffdri_level"), FIRE_SCALE,
                                 high_note("ffdri_level", ["높음", "매우높음"])),
                unsafe_allow_html=True)
    official = today["fire_grade_max"].dropna()
    worst = max(official, key=lambda g: fire_order[::-1].index(g) if g in fire_order else -1) if len(official) else "자료없음"
    st.markdown(theme.facts([
        ("낙엽 축적 높음", f"<span class='num'>{(today['leaf_level'] == '높음').sum()}</span>개 산",
         f"축적 기간인 산 {(today['leaf_weight'] > 0).sum()}개"),
        ("48시간 강수 (산 평균)", f"<span class='num'>{today['rain_48h'].mean():.1f}</span> mm",
         f"최대 {today['rain_48h'].max():.1f}mm, 평균 습도 {today['hum_mean'].mean():.0f}%"),
        ("공식 산불예보 최고 (참고)", theme.level_word(worst), "국립산림과학원 시군구 예보"),
    ]), unsafe_allow_html=True)
else:
    # ── ② 산 하나: 큰 숫자 + 눈금 막대 ─────────────────────────────
    slope = num(row.get("slope_mean_deg"), ".0f", "°")
    trail = f"등산로 {row['trail_length_m'] / 1000:.1f}km" if pd.notna(row.get("trail_length_m")) else "등산로 자료 없음"
    st.markdown(theme.head(name, day, f"{row['fire_area']}, 평균 경사 {slope}, {trail}, 단풍 절정 {row['peak_date']}"),
                unsafe_allow_html=True)
    rain_hours = row.get("rain_48h_hours")
    rain_known = pd.notna(rain_hours) and rain_hours >= SLIP_RAIN_MIN_HOURS
    since = row.get("hours_since_rain")
    slip_note = (f"48시간 강수 {row['rain_48h']:.1f}mm" if rain_known else "48시간 강수 미확인") \
        + (f", 비 그친 지 {since:.0f}시간" if pd.notna(since) else "") + f", 습도 {num(row.get('hum_mean'), '.0f', '%')}"
    g1, g2 = st.columns(2, gap="large")
    g1.markdown(theme.gauge("미끄러움", row["slip_index"], row["slip_level"], SLIP_SCALE, slip_note),
                unsafe_allow_html=True)
    g2.markdown(theme.gauge("산불 (낙엽 반영)", row["ffdri"], row["ffdri_level"], FIRE_SCALE,
                            f"낙엽 항을 빼면 {num(row['ffdri_base'], '.0f')}점 (공식 산식 그대로)"),
                unsafe_allow_html=True)
    fire_official = row["fire_grade_max"] if pd.notna(row.get("fire_grade_max")) else "자료없음"
    st.markdown(theme.facts([
        ("낙엽 축적", theme.esc(row["leaf_level"]), f"낙엽활엽수림 {row['deciduous_ratio'] * 100:.0f}%, {row['peak_phase']}"),
        ("공식 산불위험예보 (참고)", theme.level_word(fire_official),
         fire_text(row) if fire_official != "자료없음" else "11/11부터 수집"),
        ("자료", theme.esc(row["weather_source"]), f"임상도 {row.get('ratio_source', row['forest_version'])}"),
    ]), unsafe_allow_html=True)

# ── ②-2 내일·모레 예상 ─────────────────────────────────
fcast = load_forecast(file_version(FORECAST_PATH))
if fcast is not None and "slip_index" in fcast.columns:
    f = fcast[fcast["mountain_id"].isin(today["mountain_id"])].sort_values("date")
    if len(f):
        st.subheader("내일·모레 예상")
        cells = []
        for d, g in f.groupby("date"):
            if is_all:
                cells.append((d, f"미끄러움 높음 이상 <span class='num'>{g['slip_level'].isin(['높음', '매우높음']).sum()}</span>개 산",
                              f"산불 높음 이상 {g['ffdri_level'].isin(['높음', '매우높음']).sum()}개, "
                              f"최대 강수확률 {num(g['pop_max'].max(), '.0f', '%')}"))
            else:
                r = g.iloc[0]
                cells.append((d, f"미끄러움 {theme.level_word(r['slip_level'])}, 산불 {theme.level_word(r['ffdri_level'])}",
                              f"미끄러움 {num(r['slip_index'], '.0f')}, 산불 {num(r['ffdri'], '.0f')}, "
                              f"강수확률 {num(r['pop_max'], '.0f', '%')}"))
        st.markdown(theme.facts(cells), unsafe_allow_html=True)
        st.caption(f"기상청 단기예보({f['base'].iloc[0]} 발표)를 넣어 오늘과 같은 방법으로 계산한 예상입니다.")

# ── ④ 추이 그래프 · 비교 · 지도 ────────────────────────────────
trend_df = mdf.groupby("date")[["ffdri", "ffdri_base", "fire_index_max", "slip_index", "rain_48h"]].mean() \
    if is_all else mdf.set_index("date")                 # 전체면 산들의 평균
left, right = st.columns(2)
with left:
    st.subheader("산불위험지수 추이" + (" (산 평균)" if is_all else ""))
    trend = trend_df[["ffdri", "ffdri_base", "fire_index_max"]].rename(columns={
        "ffdri": "우리 (낙엽 반영)", "ffdri_base": "우리 (낙엽 전)", "fire_index_max": "공식 예보"})
    st.line_chart(trend, color=[theme.LEAF, theme.BARK, "#4F7A99"])
with right:
    st.subheader("미끄러움 지수 · 48시간 강수" + (" (산 평균)" if is_all else ""))
    st.line_chart(trend_df[["slip_index", "rain_48h"]].rename(columns={
        "slip_index": "미끄러움 지수", "rain_48h": "48시간 강수(mm)"}), color=[theme.INK, "#6E93B5"])

st.subheader(f"{day} 전체 {df['mountain_id'].nunique()}개 산 비교")
today_all = df[df["date"] == day][["mountain_name", "slip_index", "slip_level", "ffdri", "ffdri_level", "leaf_level",
                                   "rain_48h", "slope_mean_deg", "conifer_ratio", "fire_grade_max"]]
st.dataframe(today_all.sort_values("slip_index", ascending=False).rename(columns={
    "mountain_name": "산", "slip_index": "미끄러움 지수", "slip_level": "미끄러움", "ffdri": "산불지수(낙엽 반영)",
    "ffdri_level": "산불", "leaf_level": "낙엽 축적", "rain_48h": "48시간 강수(mm)", "slope_mean_deg": "평균 경사(°)",
    "conifer_ratio": "침엽수림 비율", "fire_grade_max": "공식 산불예보(참고)"}),
    hide_index=True, width="stretch",
    column_config={"침엽수림 비율": st.column_config.NumberColumn(format="percent"),
                   "미끄러움 지수": st.column_config.NumberColumn(format="%.0f"),
                   "산불지수(낙엽 반영)": st.column_config.NumberColumn(format="%.0f"),
                   "48시간 강수(mm)": st.column_config.NumberColumn(format="%.1f"),
                   "평균 경사(°)": st.column_config.NumberColumn(format="%.0f")})

st.subheader(f"{day} 산별 위험 지도")
color_by = st.radio("지도 색", ["미끄러움", "산불"], horizontal=True)
opt1, opt2, opt3, opt4 = st.columns(4)
show_all = is_all or opt1.checkbox("전체 산 보기", value=False, help="끄면 왼쪽에서 고른 산으로 확대하고 그 산만 진하게 표시합니다")
show_forest = opt2.checkbox("숲 종류 보기", value=True, help="1:5,000 임상도: 침엽수림·활엽수림·혼효림. 켜면 위험 단계는 산 테두리 색으로 보입니다")
show_trails = opt3.checkbox("등산로 보기", value=True, help="산림청 등산로 (서울+경기). 활엽수림을 지나는 부분은 그 산의 위험 단계에 따라 주황·빨강")
show_labels = opt4.checkbox("등산로 이름", value=True, help="구간 이름 (예: 신림동구간). 같은 이름은 한 번만 표시") if show_trails else False


def chip(rgb, text, line=False):
    """범례 한 칸: 색 네모(또는 선) + 글자."""
    style = (f"display:inline-block;width:22px;height:5px;background:rgb({rgb[0]},{rgb[1]},{rgb[2]});border:1px solid #fff;"
             "outline:1px solid #ccc;vertical-align:middle" if line else
             f"display:inline-block;width:12px;height:12px;border-radius:3px;background:rgba({rgb[0]},{rgb[1]},{rgb[2]},0.85);vertical-align:-1px")
    return f"<span style='margin-right:12px;white-space:nowrap'><span style='{style}'></span> {text}</span>"


mid_name = "보통" if color_by == "미끄러움" else "다소높음"
risk_legend = "".join(chip(LEVEL_COLOR[k][:3], k) for k in ["낮음", mid_name, "높음", "매우높음"])
forest_legend = "".join(chip(v[1][:3], v[0]) for v in FOREST_STYLE.values()) if show_forest else ""
trail_legend = (chip([90, 40, 10], "등산로", line=True)
                + chip([235, 35, 35], f"활엽수림 구간 (산 {color_by} {mid_name})", line=True)
                + chip([140, 0, 0], f"활엽수림 구간 (산 {color_by} 높음 이상)", line=True)) if show_trails else ""
st.markdown(f"<div style='font-size:0.85rem;line-height:2'><b>{color_by}</b> "
            f"{'(산 테두리 색)' if show_forest else '(산 색)'} &nbsp; {risk_legend}<br>"
            f"{forest_legend}{trail_legend}<span style='color:#888'>· 산·숲·등산로에 마우스를 올리면 자세한 값이 보입니다</span></div>",
            unsafe_allow_html=True)
sel_id = None if is_all else row["mountain_id"]   # 왼쪽에서 고른 산 (전체면 없음)
level_col = "slip_level" if color_by == "미끄러움" else "ffdri_level"

# 그날 산별 값 → 산 ID 를 열쇠로 하는 딕셔너리 (5주차)
today_rows = df[df["date"] == day].set_index("mountain_id")


def tooltip_fields(r):
    """
    지도에 마우스를 올렸을 때 보일 칸들 (pydeck 은 값 안의 HTML 을 글자로 바꾸므로 칸마다 따로 넘긴다).
      t_slip ① 미끄러움 (크게)   t_fire ② 산불 (크게)
      t_leaf ③ 낙엽 축적 — ①·② 의 바탕
      t_ref  ④ 강수·습도 · 경사 · 침엽수림 (참고)
      t_fc   ⑤ 다음 날 예상 (맨 아래)
    """
    official = r.get("fire_grade_max")
    out = {
        "t_slip": f"🥾 미끄러움  {LEVEL_ICON.get(r['slip_level'], '')} {r['slip_level']}  ({num(r['slip_index'], '.0f')}/100)",
        "t_fire": f"🔥 산불  {LEVEL_ICON.get(r['ffdri_level'], '')} {r['ffdri_level']}  ({num(r['ffdri'], '.0f')}/100)",
        "t_leaf": f"🍂 낙엽 축적 {r['leaf_level']} (낙엽활엽수림 {num(r['deciduous_ratio'] * 100, '.0f', '%')}) · {r['peak_phase']}",
        "t_ref": (f"참고  강수(48시간) {r['rain_48h']:.1f}mm" if pd.notna(r.get("rain_48h_hours")) and r["rain_48h_hours"] >= SLIP_RAIN_MIN_HOURS
                  else "참고  강수(48시간) 미확인")
                 + f" · 습도 {num(r.get('hum_mean'), '.0f', '%')} · 경사 {num(r.get('slope_mean_deg'), '.0f', '°')}"
                 + f" · 침엽수림 {num(r.get('conifer_ratio', float('nan')) * 100, '.0f', '%')}"
                 + (f" · 공식 산불예보 {official}" if pd.notna(official) else ""),
        "t_fc": "",
    }
    if fcast is not None and "slip_level" in fcast.columns:      # 다음 날 예상 (있으면 첫날만)
        nxt = fcast[(fcast["mountain_id"] == r["mountain_id"]) & (fcast["date"] > str(day))].sort_values("date")
        if len(nxt):
            f = nxt.iloc[0]
            out["t_fc"] = (f"📅 {f['date'][5:]} 예상  미끄러움 {f['slip_level']} · 산불 {f['ffdri_level']}"
                           f" · 강수확률 {num(f['pop_max'], '.0f', '%')}")
    return out


TIP_KEYS = ["t_slip", "t_fire", "t_leaf", "t_ref", "t_fc"]
info = {mid: {"name": f"{r['mountain_name']} · {day}", "level": r[level_col],
              **tooltip_fields(r.to_dict() | {"mountain_id": mid})}
        for mid, r in today_rows.iterrows()}

# ① 산 경계 도형: 각 도형에 그날 값과 색을 붙인다
shapes = load_shapes(file_version(MASTER / "mountain_boundary.gpkg"))
for feat in shapes["features"]:
    v = info.get(feat["properties"]["mountain_id"], {"name": "", "level": "자료없음", **{k: "" for k in TIP_KEYS}})
    feat["properties"].update(v)
    color = level_color(v["level"])
    is_sel = feat["properties"]["mountain_id"] == sel_id
    if show_forest:
        # 숲 종류를 보여 줄 때: 산 안은 옅게, 위험 단계는 굵은 테두리 색으로
        feat["properties"]["color"] = color[:3] + [35 if (show_all or is_sel) else 15]
        feat["properties"]["line"] = color[:3] + [255 if (show_all or is_sel) else 90]
        feat["properties"]["width"] = 5 if is_sel else 3
    else:
        if not show_all and not is_sel:
            color[3] = 60                               # 고르지 않은 산은 흐리게
        feat["properties"]["color"] = color
        feat["properties"]["line"] = [0, 0, 0, 255] if is_sel else [60, 60, 60, 120]
        feat["properties"]["width"] = 3 if is_sel else 1

# ② 작은 산(낙산·배봉산 등)도 보이도록 대표 위치에 점을 함께 찍는다
points = today_rows.reset_index()[["mountain_id", "lat", "lon"]].copy()
for col in ["name", "level"] + TIP_KEYS:
    points[col] = points["mountain_id"].map(lambda m: info[m][col])
points["color"] = points["level"].map(level_color)
if not show_all:                                     # 고르지 않은 산의 점도 흐리게
    points["color"] = [c if m == sel_id else c[:3] + [60] for c, m in zip(points["color"], points["mountain_id"])]

layers = [
    pdk.Layer("GeoJsonLayer", shapes, pickable=True, stroked=True, filled=True,
              get_fill_color="properties.color", get_line_color="properties.line",
              get_line_width="properties.width", line_width_units="pixels"),
    pdk.Layer("ScatterplotLayer", points, pickable=True, get_position=["lon", "lat"],
              get_fill_color="color", get_radius=120, radius_min_pixels=4,
              stroked=True, get_line_color=[255, 255, 255], line_width_min_pixels=1),
]
if show_forest:                                      # 숲 종류 (산 경계 위, 등산로 아래)
    forest = load_forest(file_version(FOREST_PIECES_FILE) + file_version(SEOUL_PIECES_V1))
    feats = [f | {"properties": {k: "" for k in TIP_KEYS} | f["properties"]}
             for f in forest["features"] if show_all or f["properties"]["mountain_id"] == sel_id]
    layers.insert(1, pdk.Layer("GeoJsonLayer", {"type": "FeatureCollection", "features": feats},
                               pickable=True, stroked=False, filled=True, get_fill_color="properties.color"))
trails, trail_labels = load_trails(file_version(TRAILS_FILE))
if show_trails and trails:
    feats = [t for mid, lst in trails.items() if show_all or mid == sel_id for t in lst]
    fc = {"type": "FeatureCollection", "features": feats}
    # 흰 테두리(아래) + 진한 갈색 선(위) 두 겹 → 어떤 색 위에서도 잘 보이게. 위험 요소가 적힌 구간은 빨간 선
    layers.append(pdk.Layer("GeoJsonLayer", fc, pickable=False, stroked=True, filled=False,
                            get_line_color=[255, 255, 255, 230], get_line_width=6, line_width_units="pixels"))
    layers.append(pdk.Layer("GeoJsonLayer", fc, pickable=True, stroked=True, filled=False,
                            get_line_color=[90, 40, 10, 255], get_line_width=3, line_width_units="pixels"))
    # 활엽수림을 지나는 부분: 그 산의 위험 단계가 보통 이상이면 빨강, 높음 이상이면 진한 빨강 (낙엽 + 위험이 겹치는 곳)
    leaf_parts = load_trail_leaf(file_version(TRAILS_BROADLEAF_FILE))
    hot = []
    for mid, lst in leaf_parts.items():
        if not (show_all or mid == sel_id) or mid not in info:
            continue
        lv = info[mid]["level"]
        if lv not in LEAF_TRAIL_COLOR:
            continue
        r = today_rows.loc[mid]
        for t in lst:
            pr = t["properties"]
            hot.append({"type": "Feature", "geometry": t["geometry"], "properties": {
                "mountain_id": mid, "color": LEAF_TRAIL_COLOR[lv],
                "name": f"🍂 활엽수림 구간 · {pr['sect'] or '이름 없는 구간'}",
                "t_slip": info[mid]["t_slip"], "t_fire": info[mid]["t_fire"],
                "t_leaf": f"낙엽이 쌓이는 숲(활엽수림)을 지나는 부분 {pr['len']:.0f}m · 낙엽 축적 {r['leaf_level']}",
                "t_ref": f"색 기준: 이 산의 {color_by} 단계 '{lv}'", "t_fc": ""}})
    if hot:
        layers.append(pdk.Layer("GeoJsonLayer", {"type": "FeatureCollection", "features": hot}, pickable=True,
                                stroked=True, filled=False, get_line_color="properties.color",
                                get_line_width=4, line_width_units="pixels"))
    if show_labels and not is_all:                     # 이름은 산 하나를 골랐을 때만 (전체에선 너무 많음)
        labels = pd.DataFrame(trail_labels.get(sel_id, []))
        if len(labels):
            layers.append(pdk.Layer("TextLayer", labels, get_position=["lon", "lat"], get_text="text",
                                    get_size=15, get_color=[60, 30, 10, 255], size_units=pdk.types.String("pixels"),
                                    character_set=pdk.types.String("".join(sorted(set("".join(labels["text"]))))),   # 한글은 쓰인 글자를 직접 알려 줘야 그려짐
                                    font_family=pdk.types.String("Apple SD Gothic Neo, Noto Sans KR, Malgun Gothic, sans-serif"),   # 글자 값은 String 으로 감싸야 그대로 전달됨 font_weight=700,
                                    background=True, get_background_color=[255, 255, 255, 220],
                                    background_padding=[3, 1, 3, 1], get_text_anchor="'middle'",
                                    get_alignment_baseline="'bottom'", get_pixel_offset=[0, -6]))

tooltip = {"html": ("<div style='font-size:14px;font-weight:700;margin-bottom:4px'>{name}</div>"
                    "<div style='font-size:19px;font-weight:700'>{t_slip}</div>"
                    "<div style='font-size:19px;font-weight:700;margin-bottom:4px'>{t_fire}</div>"
                    "<div style='font-size:13px'>{t_leaf}</div>"
                    "<div style='font-size:12px;color:#666;margin-top:4px'>{t_ref}</div>"
                    "<div style='font-size:12px;color:#666'>{t_fc}</div>"),
           "style": {"backgroundColor": "white", "color": "black", "lineHeight": "1.5", "maxWidth": "460px"}}
def fit_view(features, mids):
    """고른 산(들)의 경계 상자에 맞춰 지도 중심·확대 정도를 정한다 (작은 산은 크게, 큰 산은 작게)."""
    import math
    xs, ys = [], []
    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for x in c:
                walk(x)
    for f in features:
        if f["properties"]["mountain_id"] in mids:
            walk(f["geometry"]["coordinates"])
    if not xs:
        return pdk.ViewState(latitude=37.56, longitude=126.99, zoom=10)
    span = max(max(xs) - min(xs), (max(ys) - min(ys)) * 1.25, 0.004)       # 경도 기준 폭 (위도는 화면 비율 보정)
    zoom = min(max(math.log2(260 / span), 9.5), 15.5)                       # 산이 지도 안에 여유 있게 들어오게
    return pdk.ViewState(latitude=(min(ys) + max(ys)) / 2, longitude=(min(xs) + max(xs)) / 2, zoom=zoom)


st.pydeck_chart(pdk.Deck(layers=layers, tooltip=tooltip, map_style=pdk.map_styles.CARTO_LIGHT,   # 밝은 배경지도
                         initial_view_state=fit_view(shapes["features"], set(today["mountain_id"]) if is_all
                                                     else set(df["mountain_id"]) if show_all else {sel_id})), height=560,
                key=f"map_{sel_id}_{day}_{color_by}_{show_all}_{show_forest}_{show_trails}_{show_labels}")   # 고를 때마다 지도를 새로 그림

# ── ⑤ 출처 · 한계 ─────────────────────────────────────────────
with st.expander("데이터 출처와 한계"):
    st.markdown("""
- **낙엽 축적**은 실제 낙엽량 측정값이 아니라 *낙엽활엽수림 비율 × 단풍 절정 기간 가중치*(절정 2주 전 0.5, 절정~6주 후 1.0)로 만든 추정 지표입니다. 단풍 절정일은 국립수목원 예측(잎 50% 기준).
- **산불**: 국가산불위험예보시스템 산불위험지수 산식('24.7. 산불연구과) = {7×기상지수 + 1.5×임상지수 + 1.5×지형지수} × 일가중치에 **1.5×낙엽지수** 항을 더한 우리 지수입니다. 공식 시스템은 시간·100m 격자로 계산하지만, 우리는 산마다 하루 값(전날 12시~당일 12시의 최고기온·평균 습도·평균 풍속·강수)으로 계산합니다. 지형지수 0~10 환산, 발화지점 위치(산 안 상대 높이)는 프로젝트 가정입니다.
- **미끄러움**: 공식 지수가 없어 미끄러짐 원리(필요한 마찰 > 바닥 마찰)를 바탕으로 설계한 지수입니다. 100 × (0.6×습윤 + 0.4×낙엽) × (0.5 + 0.5×경사). 습윤 = 비 그친 뒤 48시간 동안 줄어드는 값 × 습도. 가중치·등급은 팀 가정값입니다.
- **산 경계·임상도**: 산림청 1:5,000 임상도(서울+경기). 북한산·수락산·불암산·관악산·청계산·인능산·봉산 7개 산은 OSM 숲을 골라 경기 쪽까지 넓힌 **분석용 경계**입니다 (공식 산 경계 아님).
- **지형(고도·방위·경사)**: DEM(국토지리정보원 90m 도엽, 30m 로 바꿀 수 있음). 경사는 등산로를 따라 잰 값, 등산로 자료가 없는 산은 산 전체 평균입니다.
- **기상**: 기상청 초단기실황(5km 격자), 빠진 시간은 ASOS 서울(108). **내일·모레**는 기상청 단기예보.
- **공식 산불위험예보**(국립산림과학원, 시군구)는 우리 계산이 공식 산식을 잘 재현하는지 비교하는 참고값입니다.
- 이 화면은 사고 확률이 아니라 **환경 조건을 조합한 안내**입니다.
""")
