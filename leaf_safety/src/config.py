"""
config.py | 프로젝트 전체 설정 (경로 · 대상 산 · API 주소 · 점수 기준값)
다른 파일은 `from config import ...` 로 가져다 쓴다. 기준값을 바꾸려면 이 파일만 고친다.
"""
from pathlib import Path

# ── 1. 폴더 경로 ───────────────────────────────────────────
ROOT      = Path(__file__).resolve().parent.parent   # leaf_safety 폴더
RAW       = ROOT / "data" / "raw"         # 원본 (수정 금지)
MASTER    = ROOT / "data" / "master"      # 한 번 만들면 고정되는 표 (산 정보·지형·임상도 조각)
LOG       = ROOT / "data" / "log"         # 매시간·매일 쌓이는 수집 기록
PROCESSED = ROOT / "data" / "processed"   # 최종 결합 표 (앱이 읽음)
OUTPUTS   = ROOT / "outputs"              # 검증 표·그림
KEYS      = ROOT / "keys"                 # API 키 (⚠ 깃허브 업로드 금지)
ENCODING  = "utf-8-sig"                   # 엑셀에서 한글이 깨지지 않게

# ── 2. 대상 산 (21개) ──────────────────────────────────────
# name: 산 이름 / fire_area: 공식 산불예보에서 볼 자치구 / gyeonggi_km: (참고) 경기 쪽 확장 거리
MOUNTAINS = {
    "M001": {"name": "개운산", "fire_area": "성북구",   "gyeonggi_km": 0},
    "M002": {"name": "관악산", "fire_area": "관악구",   "gyeonggi_km": 5},
    "M004": {"name": "까치산", "fire_area": "관악구",   "gyeonggi_km": 0},
    #  ↑ 경계 도형 위치가 관악구 남현동·동작구 사당동 쪽 까치산이라 관악구
    "M005": {"name": "낙산",   "fire_area": "종로구",   "gyeonggi_km": 0},
    "M006": {"name": "남산",   "fire_area": "중구",     "gyeonggi_km": 0},
    "M007": {"name": "대모산", "fire_area": "강남구",   "gyeonggi_km": 0},
    "M008": {"name": "배봉산", "fire_area": "동대문구", "gyeonggi_km": 0},
    "M009": {"name": "봉산",   "fire_area": "은평구",   "gyeonggi_km": 3},
    "M010": {"name": "봉제산", "fire_area": "강서구",   "gyeonggi_km": 0},
    "M011": {"name": "북악산", "fire_area": "종로구",   "gyeonggi_km": 0},
    "M012": {"name": "북한산", "fire_area": "종로구",   "gyeonggi_km": 8},
    "M013": {"name": "불암산", "fire_area": "노원구",   "gyeonggi_km": 4},
    "M014": {"name": "수락산", "fire_area": "노원구",   "gyeonggi_km": 5},
    "M015": {"name": "안산",   "fire_area": "서대문구", "gyeonggi_km": 0},
    "M016": {"name": "영축산", "fire_area": "노원구",   "gyeonggi_km": 0},
    "M017": {"name": "용마산", "fire_area": "중랑구",   "gyeonggi_km": 0},
    "M018": {"name": "우면산", "fire_area": "서초구",   "gyeonggi_km": 0},
    "M019": {"name": "인능산", "fire_area": "서초구",   "gyeonggi_km": 3},
    "M020": {"name": "인왕산", "fire_area": "종로구",   "gyeonggi_km": 0},
    "M021": {"name": "청계산", "fire_area": "서초구",   "gyeonggi_km": 5},
    "M022": {"name": "초안산", "fire_area": "노원구",   "gyeonggi_km": 0},
}

# 북한산은 서울 쪽 경계가 남쪽 산자락뿐이라 대표 지점을 정상(백운대)으로 지정
SUMMIT_OVERRIDE = {
    "M012": (37.6586, 126.9779),     # 북한산 백운대
}

# 경기 쪽까지 경계를 넓힌 7개 산 (북한산·수락산·불암산·관악산·청계산·인능산·봉산)
EXPANDED_MOUNTAINS = ["M002", "M009", "M012", "M013", "M014", "M019", "M021"]
FOREST_VERSION_NOTE = {"expanded": "서울+경기 확장 경계 (OSM 숲 선택 + 경기 임상도)",
                       "seoul":    "서울특별시 도시자연공원구역"}

# ── 3. ① 구역: 산 경계 · 임상도 · 등산로 · DEM ───────────────
BOUNDARY_FILE  = MASTER / "mountain_boundary.gpkg"      # 산 경계 (서울 도시자연공원구역 + 경기 7개 산 OSM 확장, 팀 전처리)
FOREST_RAW_DIR = RAW / "forest"                         # 1:5,000 임상도 원본 (서울 11.shp + 경기 7개 산)
TRAILS_RAW_DIR = RAW / "trails"                         # 산림청 등산로 원본 (서울 11.shp + 경기 41.shp)
DEM_DIR        = RAW / "dem"                            # DEM (국토지리정보원 90m 도엽 4장, .img/.tif)
# s1_area_layers.py / s1_area_terrain.py 결과
FOREST_PIECES_FILE    = MASTER / "forest_pieces_v3.gpkg"         # 산 경계 안 임상도 조각
FOREST_RATIO_FILE     = MASTER / "forest_ratio_v3.csv"           # 산별 침엽·활엽·혼효·낙엽활엽수 비율
TRAILS_RESULT_FILE    = MASTER / "trails_v3.geojson"             # 산 경계 안 등산로
TRAILS_BROADLEAF_FILE = MASTER / "trails_broadleaf_v3.geojson"   # 등산로 중 활엽수림을 지나는 부분
TERRAIN_FILE          = MASTER / "terrain.csv"                   # 산별 지형지수·경사
# 원본이 없을 때 대신 쓰는 이전 버전 (서울 쪽만)
SEOUL_PIECES_V1       = MASTER / "forest_pieces_v1_seoul.gpkg"   # 서울 임상도 조각 (대표 지점·기상 격자 계산에도 사용)
SEOUL_TRAILS_V1       = MASTER / "trails_v1_seoul.geojson"
FOREST_RATIO_V2_FILE  = MASTER / "forest_ratio_v2_seoul_gyeonggi.csv"
TRAILS_FILE = TRAILS_RESULT_FILE if TRAILS_RESULT_FILE.exists() else SEOUL_TRAILS_V1   # 앱·지형 계산이 쓸 등산로

# ── 4. ② 낙엽: 단풍 절정일 ─────────────────────────────────
FOLIAGE_XLSX = RAW / "foliage" / "seoul_mountain_foliage_peak_2026_21.xlsx"   # 국립수목원 예측 (잎 50% 기준)
PEAK_DATE_DEFAULT   = "2026-11-07"                                  # 엑셀에 없는 산에 쓸 기본값
PEAK_DEFAULT_SOURCE = "기상청 서울 단풍나무 절정 10년 평균(2016~2025)"

# ── 5. API (공공데이터포털 키는 keys/kma_key.txt 첫 줄) ──────
START_DATE   = "2026-10-01"               # 기상 자료를 쌓기 시작한 날 (그 전은 ASOS 로 채움)
KMA_KEY_FILE = KEYS / "kma_key.txt"
# 기상청 초단기실황 (매시간, 5km 격자)
KMA_NCST_URL = "http://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtNcst"
# 기상청 단기예보 (하루 8번 발표, 약 3일 뒤까지, 5km 격자) → "내일·모레 예상"에 사용
#   초단기실황과 같은 서비스(VilageFcstInfoService_2.0)라 같은 키로 됨
KMA_FCST_URL = "http://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
FCST_BASE_HOURS = [2, 5, 8, 11, 14, 17, 20, 23]   # 발표 시각 (발표 10분 뒤부터 조회 가능)
# 기상청 ASOS 시간자료 (어제까지, 서울 관측소 108)  → 과거 기간 채우기용
ASOS_URL = "http://apis.data.go.kr/1360000/AsosHourlyInfoService/getWthrDataList"
ASOS_STATION = "108"

# 공식 산불위험예보 (검증·참고용) — 국립산림과학원, 같은 공공데이터포털 키
FIRE_KEY_FILE = KEYS / "fire_key.txt"
# 국립산림과학원 산불위험예보정보 (공공데이터포털 15084817)
#   서비스 주소(End Point): https://apis.data.go.kr/1400377/forestPointV2
#   시군구 기능 이름: forestPointListSigunguSearchV2
#   localAreas = 5자리 시군구 코드를 쉼표로 이어서 한 번에 요청
FIRE_BASE = "https://apis.data.go.kr/1400377/forestPointV2"
FIRE_OPERATIONS = ["forestPointListSigunguSearchV2", "forestPointListSigunguSearch"]
FIRE_SIDO_CODE = "11"         # 상위 시도 코드 (서울 = 11)
SEOUL_GU_CODE = {             # 행정표준코드 시군구 5자리
    "종로구": "11110", "중구": "11140", "용산구": "11170", "성동구": "11200", "광진구": "11215",
    "동대문구": "11230", "중랑구": "11260", "성북구": "11290", "강북구": "11305", "도봉구": "11320",
    "노원구": "11350", "은평구": "11380", "서대문구": "11410", "마포구": "11440", "양천구": "11470",
    "강서구": "11500", "구로구": "11530", "금천구": "11545", "영등포구": "11560", "동작구": "11590",
    "관악구": "11620", "서초구": "11650", "강남구": "11680", "송파구": "11710", "강동구": "11740",
}

# 경기 쪽 산불위험예보 (경기까지 넓힌 7개 산)
#   경기도(상위 시도 코드 41) 시군 코드. 구가 있는 시는 시 코드와 구 코드를 같이 보낸다
#   (응답이 '고양시' 로 오는지 '고양시 덕양구' 로 오는지 확인 전이라 둘 다 요청 → 이름으로 찾음)
FIRE_GG_SIDO_CODE = "41"
GYEONGGI_CODE = {
    "의정부시": ["41150"], "남양주시": ["41360"], "양주시": ["41630"], "과천시": ["41290"], "의왕시": ["41430"],
    "고양시 덕양구": ["41280", "41281"], "안양시 만안구": ["41170", "41171"], "성남시 수정구": ["41130", "41131"],
}
#   산별 경기 쪽 시군 (산 경계가 걸친 곳). 앞 단어(시)·뒤 단어(구) 중 응답에 있는 이름으로 찾는다
MOUNTAIN_GG_AREAS = {
    "M012": ["고양시 덕양구", "의정부시", "양주시"],     # 북한산
    "M014": ["의정부시", "남양주시"],                   # 수락산
    "M013": ["남양주시"],                               # 불암산
    "M002": ["과천시", "안양시 만안구"],                # 관악산
    "M021": ["과천시", "성남시 수정구", "의왕시"],      # 청계산
    "M019": ["성남시 수정구"],                          # 인능산
    "M009": ["고양시 덕양구"],                          # 봉산
}

# 경기도 구조활동 현황 (검증7 산악사고) — 경기데이터드림 키 keys/gg_key.txt
GG_KEY_FILE    = KEYS / "gg_key.txt"
GG_RESCUE_URL  = "https://openapi.gg.go.kr/RescueAction"
#   우리 산의 경기 쪽 동네 → 산 (2025년 사고 상세 위치 '수락산', '관악산 연주암', '청계산 매봉' 등으로 확인)
#   (요청 시군명, 발생 읍면동명) : 산 ID
#   ※ 의정부 호원동은 도봉산·사패산 사고라 제외, 인능산은 경기 쪽 사고가 구분되지 않아 제외
RESCUE_AREAS = {
    ("고양시 덕양구", "북한동"): "M012", ("고양시 덕양구", "효자동"): "M012", ("고양시 덕양구", "지축동"): "M012",
    ("의정부시", "장암동"): "M014", ("남양주시", "별내면"): "M014",
    ("남양주시", "별내동"): "M013",
    ("과천시", "중앙동"): "M002", ("안양시 만안구", "석수동"): "M002",
    ("과천시", "막계동"): "M021", ("성남시 수정구", "상적동"): "M021", ("의왕시", "청계동"): "M021",
    ("고양시 덕양구", "향동동"): "M009",
}
RESCUE_PLACE = "산"                         # 사고장소 구분
RESCUE_CAUSES = ["산악", "추락"]            # 사고원인 구분 (산악 = 실족·조난 등 산악사고)

# ── 6. 점수 기준값 ─────────────────────────────────────────
# (1) 낙엽 축적 기간: 단풍 절정 2주 전 ~ 6주 후, 절정 이후 가중치가 더 큼
LEAF_BEFORE_DAYS = 14          # 절정 14일 전부터
LEAF_AFTER_DAYS  = 42          # 절정 42일 후까지
LEAF_W_BEFORE    = 0.5         # 절정 전 2주 가중치
LEAF_W_AFTER     = 1.0         # 절정 ~ 6주 후 가중치
#   낙엽 지수(0~1) = 낙엽활엽수림 비율 × 기간 가중치 → 화면 단계
LEAF_BANDS = [(0.5, "높음"), (0.25, "보통"), (0.0001, "낮음"), (-1, "축적 기간 아님")]

# (2) 산불위험지수 FFDRI = {7×기상지수(DWI) + 1.5×임상지수(FMI) + 1.5×지형지수(TMI) [+ 1.5×낙엽지수(LMI)]} × 일가중치
FIRE_W = {"dwi": 7.0, "fmi": 1.5, "tmi": 1.5, "lmi": 1.5}
#   사전기상지수 PreDWI = 1 / (1 + exp(-z)),  z = a + b×최고기온 + c×상대습도 + d×실효습도 + e×평균풍속
#   (문서 식 [1 + exp{z}^-1]^-1 을 풀어 쓴 것. 실효습도는 봄철 식에만 있음)
DWI_COEF = {"spring": {"a": 2.706, "tmax": 0.088, "rh": -0.055, "eh": -0.023, "ws": -0.104},   # 1~6월
            "autumn": {"a": 1.099, "tmax": 0.117, "rh": -0.069, "eh": 0.0,    "ws": -0.182}}   # 7~12월
#   사전기상지수 → 기상지수 1~10 (예측 확률 구간의 위쪽 끝값, 이 값 이하이면 그 단계)
DWI_RECLASS = {"spring": [.1183, .1878, .2571, .3320, .4089, .4932, .5861, .6862, .7820, 1.0],
               "autumn": [.0265, .0409, .0575, .0750, .0968, .1258, .1601, .2072, .2859, 1.0]}
#   강우효과 RNE: (이 값 미만 mm, 지수)
RNE_TABLE = [(1, 1.0), (5, 0.5), (10, 0.4), (50, 0.4), (100, 0.2), (float("inf"), 0.1)]
#   일 가중치 (월 → 가중치, 3·4월은 10일 단위)
DAY_WEIGHT = {1: 0.85, 2: 0.85, 5: 0.85, 6: 0.8, 7: 0.33, 8: 0.33, 9: 0.5, 10: 0.61, 11: 0.78, 12: 0.83}
DAY_WEIGHT_3_4 = {3: [0.9, 0.95, 1.0], 4: [1.0, 0.95, 0.9]}     # 1~10일, 11~20일, 21일~
#   임상지수 FMI: 활엽수림 2, 혼효림 3, 침엽수림 10 (문서 표의 '침엽수림 2' 는 '활엽수림 2' 의 오기로 봄) → 면적 가중 평균
FMI_SCORE = {"broad": 2.0, "mixed": 3.0, "conifer": 10.0}
#   지형지수 TMI: 방위 + 발화지점(산 안 상대 높이) + 고도 → 합(최대 15)을 0~10 으로 환산
ASPECT_SCORE = {"N": 2.5, "NE": 4.5, "E": 1.5, "SE": 4.0, "S": 4.0, "SW": 5.0, "W": 2.5, "NW": 4.5}
POSITION_SCORE = [(0.8, 0.5, "산정"), (0.6, 0.5, "산복상부"), (0.4, 1.0, "산복하부"), (0.2, 1.5, "산록상부"), (-1, 5.0, "산록하부")]
ELEV_SCORE = [(876, 1), (628, 2), (380, 3), (132, 4), (-9999, 5)]     # (이 고도 이상 m, 지수)
FLAT_DEG = 2.0                 # 경사 2° 미만 칸은 방위 없음 (평지)
#   등급 (공식 산불위험예보와 같은 구간)
FIRE_BANDS = [(86, "매우높음"), (66, "높음"), (51, "다소높음"), (-1, "낮음")]
#   일 단위 기상 입력 (공식 시스템은 시간 자료, 우리는 하루 값으로 계산 → 가정)
#     전날 12시~당일 12시 24시간의 최고기온 · 평균 습도 · 평균 풍속 · 강우 합계
#   구간 끝 시각: 공식 예보가 낮 12시 무렵 발표되므로 그 시각까지의 기상만 반영 (오후 값은 다음 날 지수에 반영)
FIRE_RAIN_END_HOUR = 12
#   기온·습도·풍속도 같은 12시 기준으로 할지: True = 전날 12시~당일 12시, False = 그날 0~23시 (강우는 항상 12시 기준)
FIRE_WEATHER_NOON = False

# (3) 미끄러움 지수 (0~100)
#     습윤 W = (1 − 비 그친 뒤 경과시간/48) × 상대습도/100   (최근 48시간 강수 ≥ 1mm 일 때만, 아니면 0)
#     낙엽 L = 낙엽 지수 (위 (1))
#     경사 S = min(평균 경사 / 20°, 1)      ← 20° 내리막에서 필요한 마찰이 평지의 약 2배 (Redfern & DiPasquale 1997)
#     바닥 미끄러움 F = 0.6×W + 0.4×L,  미끄러움 지수 = 100 × F × (0.5 + 0.5×S)
SLIP_RAIN_HOURS     = 48
SLIP_RAIN_MM        = 1.0
SLIP_RAIN_MIN_HOURS = 40       # 48시간 중 값이 있는 시간이 이보다 적으면 '강수 미확인'
SLIP_W_WET  = 0.6
SLIP_W_LEAF = 0.4
SLIP_SLOPE_FULL_DEG = 20.0
SLIP_BANDS = [(75, "매우높음"), (50, "높음"), (25, "보통"), (-1, "낮음")]

# (참고) 낙엽 축적 가능성 단계: 낙엽활엽수림 비율 (산림청 임상 구분 75% 기준을 빌려 씀)
LEAF_POT_HIGH = 0.75
LEAF_POT_MID  = 0.50
