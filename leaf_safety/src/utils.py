"""
================================================================
utils.py  |  여러 파일에서 같이 쓰는 함수
================================================================
[목적]       ① CSV 저장 후 다시 읽어서 검산 + 엑셀 보기용 xlsx  save_and_check()
             ② 수집 로그에 새 데이터 이어 붙이기   append_log()
             ③ API 키 파일 읽기                   read_key()
             ④ 위도·경도 → 기상청 격자 변환        latlon_to_grid()
"""
import math
import pandas as pd
from config import ENCODING


# ────────────────────────────────────────────────────────────
# ① 저장 + 검산
# ────────────────────────────────────────────────────────────
def save_and_check(df, path):
    """
    표(df)를 CSV로 저장한 뒤, 다시 읽어서 행·열 수와 열 이름이 같은지 확인한다.

    매개변수  df   : 저장할 DataFrame
              path : 저장 경로 (Path 객체)
    반환값    다시 읽은 DataFrame
    """
    path.parent.mkdir(parents=True, exist_ok=True)       # 폴더가 없으면 만든다
    df.to_csv(path, index=False, encoding=ENCODING)      # index=False: 0,1,2… 번호 열 저장 안 함

    saved = pd.read_csv(path, encoding=ENCODING)         # 다시 읽기
    if saved.shape != df.shape:
        raise ValueError(f"저장 검산 실패: 행·열 수 {saved.shape} ≠ {df.shape}")
    if list(saved.columns) != list(df.columns):
        raise ValueError("저장 검산 실패: 열 이름이 다름")

    print(f"  [저장] {path.name}  ({saved.shape[0]}행 × {saved.shape[1]}열)")
    save_excel_view(df, path.with_suffix(".xlsx"))      # 엑셀로 보기 좋은 복사본도 같이 만든다
    return saved


def save_excel_view(df, xlsx_path):
    """
    엑셀에서 보기 좋은 .xlsx 복사본을 만든다. (CSV 와 내용은 같음)
      · 날짜·시간을 '글자'로 넣어서 엑셀이 멋대로 날짜 모양을 바꾸지 않는다 → #### 이 안 생김
      · 열 너비를 내용 길이에 맞추고, 첫 줄(열 이름)을 고정한다
    ⚠ 이 xlsx 는 "보기용"이다. 코드는 CSV 만 읽으므로 xlsx 를 고쳐도 결과에 반영되지 않는다.
    """
    try:
        from openpyxl.utils import get_column_letter
        with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="data")
            ws = writer.sheets["data"]
            ws.freeze_panes = "A2"                                   # 열 이름 줄 고정
            for i, col in enumerate(df.columns, start=1):
                sample = [str(v) for v in df[col].head(500)]         # 앞 500줄로 길이 추정
                width = max([len(str(col))] + [len(v) for v in sample]) + 2
                ws.column_dimensions[get_column_letter(i)].width = min(width * 1.2, 60)
    except Exception as e:                                           # 보기용이라 실패해도 수집은 계속
        print(f"  (엑셀 보기용 파일 생략: {e})")


# ────────────────────────────────────────────────────────────
# ② 로그 이어 붙이기
# ────────────────────────────────────────────────────────────
def append_log(df_new, path, key_cols):
    """
    새로 받은 데이터를 기존 로그 파일 아래에 이어 붙인다.
    같은 시각을 두 번 받으면 중복이 생기므로 key_cols 기준으로 '나중 것'만 남긴다.

    매개변수  df_new   : 이번에 받은 데이터
              path     : 로그 파일 경로
              key_cols : 중복 판단 열 목록  예) ["mountain_id", "datetime"]
    """
    if df_new is None or len(df_new) == 0:
        print(f"  [건너뜀] {path.name}: 새 데이터 없음")
        return None

    if path.exists():                                   # 두 번째 실행부터
        old = pd.read_csv(path, encoding=ENCODING)
        df_all = pd.concat([old, df_new], ignore_index=True)
    else:                                               # 처음 실행
        df_all = df_new
    df_all = normalize_dates(df_all)                    # 엑셀로 저장해서 날짜 모양이 바뀐 경우 되돌림

    df_all = df_all.drop_duplicates(subset=key_cols, keep="last")
    df_all = df_all.sort_values(key_cols).reset_index(drop=True)
    return save_and_check(df_all, path)


def normalize_dates(df):
    """
    날짜 열 모양을 팀 규칙으로 통일한다.
      datetime → 'YYYY-MM-DD HH:00',  date → 'YYYY-MM-DD'
    ⚠ CSV 를 엑셀에서 열고 '저장'하면 '2026.10.1 0:00' 처럼 바뀐다.
      엑셀로 볼 때는 같은 이름의 .xlsx(보기용)를 여는 것을 추천.
    """
    df = df.copy()
    if "datetime" in df.columns:
        t = pd.to_datetime(df["datetime"].astype(str).str.replace(".", "-", regex=False),
                           format="mixed", errors="coerce")
        df["datetime"] = t.dt.strftime("%Y-%m-%d %H:00")
    if "date" in df.columns:
        t = pd.to_datetime(df["date"].astype(str).str.replace(".", "-", regex=False),
                           format="mixed", errors="coerce")
        df["date"] = t.dt.strftime("%Y-%m-%d")
    return df


# ────────────────────────────────────────────────────────────
# ③ API 키 읽기
# ────────────────────────────────────────────────────────────
def read_key(path):
    """키 파일 첫 줄을 읽어 돌려준다. 파일이 없으면 무엇을 해야 하는지 알려 준다."""
    try:
        with open(path, encoding="utf-8-sig") as f:      # 6주차 with open (-sig: 맨 앞 BOM 제거)
            lines = [line.strip() for line in f if line.strip()]   # 빈 줄은 건너뜀
        key = lines[0] if lines else ""
    except FileNotFoundError:                            # 6주차 예외 처리
        raise SystemExit(
            f"\n[키 없음] {path} 파일이 없습니다.\n"
            f"공공데이터포털 '일반 인증키(Decoding)'를 이 파일 첫 줄에 붙여 넣으세요."
        )
    if not key:                                          # 파일은 있는데 비어 있을 때
        raise SystemExit(f"\n[키 비어 있음] {path} 파일이 비어 있습니다. 첫 줄에 인증키를 붙여 넣으세요.")
    return key


def safe_err(e):
    """오류 메시지에서 인증키(serviceKey=…, key=…)를 *** 로 가린다. 로그·화면에 키가 남지 않게."""
    import re
    return re.sub(r"((?:serviceKey|key)=)[^&\s'\")]+", r"\1***", str(e))


def api_error(data):
    """공공데이터포털 오류 응답이면 오류 문장을, 정상이면 None 을 돌려준다."""
    if isinstance(data, dict) and "OpenAPI_ServiceResponse" in data:
        h = data["OpenAPI_ServiceResponse"].get("cmmMsgHeader", {})
        return f"{h.get('returnAuthMsg')} ({h.get('errMsg')})"
    if isinstance(data, dict) and "response" in data:
        head = data["response"].get("header", {})
        if head.get("resultCode") not in ("00", None):
            return f"{head.get('resultMsg')} (코드 {head.get('resultCode')})"
    return None


# ────────────────────────────────────────────────────────────
# ④ 위도·경도 → 기상청 5km 격자 (nx, ny)
# ────────────────────────────────────────────────────────────
def latlon_to_grid(lat, lon):
    """
    기상청 단기예보 API 활용가이드의 변환식(람베르트 정각원추도법)을 옮긴 것.
    수식은 몰라도 된다. "좌표를 넣으면 격자 번호가 나온다"만 기억하면 된다.

    검산: 서울시청 (37.5665, 126.9780) → (60, 127)
    """
    RE, GRID = 6371.00877, 5.0                  # 지구 반지름(km), 격자 간격(km)
    SLAT1, SLAT2 = 30.0, 60.0                   # 투영 기준 위도
    OLON, OLAT = 126.0, 38.0                    # 기준점 경도·위도
    XO, YO = 43, 136                            # 기준점 격자 위치
    D = math.pi / 180.0

    re = RE / GRID
    s1, s2, olon, olat = SLAT1 * D, SLAT2 * D, OLON * D, OLAT * D
    sn = math.log(math.cos(s1) / math.cos(s2)) / math.log(
        math.tan(math.pi * 0.25 + s2 * 0.5) / math.tan(math.pi * 0.25 + s1 * 0.5))
    sf = math.tan(math.pi * 0.25 + s1 * 0.5) ** sn * math.cos(s1) / sn
    ro = re * sf / math.tan(math.pi * 0.25 + olat * 0.5) ** sn

    ra = re * sf / math.tan(math.pi * 0.25 + lat * D * 0.5) ** sn
    theta = lon * D - olon
    if theta > math.pi:
        theta -= 2.0 * math.pi
    if theta < -math.pi:
        theta += 2.0 * math.pi
    theta *= sn

    nx = int(math.floor(ra * math.sin(theta) + XO + 0.5))
    ny = int(math.floor(ro - ra * math.cos(theta) + YO + 0.5))
    return nx, ny


# ────────────────────────────────────────────────────────────
# ⑤ 산별 대표 지점 (위도·경도)
# ────────────────────────────────────────────────────────────
def mountain_points(gpkg_path, override=None):
    """
    산 경계 도형 파일에서 산마다 "대표 지점" 하나를 구한다.
      · 대표 지점 = 도형 '안쪽'에 반드시 들어가는 점 (representative_point)
        중심점(centroid)은 모양이 휘어 있으면 산 밖에 찍힐 수 있어서 쓰지 않는다.
      · override 딕셔너리에 좌표가 있는 산은 그 좌표를 쓴다 (예: 북한산 백운대)

    반환값  mountain_id | lat | lon | point_source  표 (위도·경도, 소수점 6자리)
    """
    import geopandas as gpd                                     # 이 함수에서만 필요해서 안에서 불러옴
    gdf = gpd.read_file(gpkg_path).to_crs(5179)                 # 미터 좌표계에서 계산
    one = gdf.dissolve(by="mountain_id").reset_index()          # 산별로 조각을 하나로
    pts = one.set_geometry(one.representative_point()).to_crs(4326)
    table = pd.DataFrame({"mountain_id": pts["mountain_id"],
                          "lat": pts.geometry.y.round(6), "lon": pts.geometry.x.round(6),
                          "point_source": "공원구역 대표 지점"})
    for mid, (lat, lon) in (override or {}).items():
        table.loc[table["mountain_id"] == mid, ["lat", "lon", "point_source"]] = [lat, lon, "정상 좌표 지정"]
    return table


# ────────────────────────────────────────────────────────────
# ⑥ 그래프 한글 글꼴
# ────────────────────────────────────────────────────────────
def set_korean_font():
    """컴퓨터에 설치된 한글 글꼴 중 하나를 골라 matplotlib 에 설정한다 (맥/윈도우 모두)."""
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in ["AppleGothic", "Apple SD Gothic Neo", "Malgun Gothic", "NanumGothic", "Noto Sans CJK KR"]:
        if name in installed:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False      # 마이너스 기호 깨짐 방지


if __name__ == "__main__":
    # 이 파일을 직접 실행하면 격자 변환 검산만 한다:  python src/utils.py
    print("서울시청 →", latlon_to_grid(37.5665, 126.9780), "(정답: (60, 127))")
