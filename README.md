> 저장소 구성: **[leaf_safety/](leaf_safety)** 낙엽길 안전예보 코드 · **[낙엽바삭지도_전처리/](낙엽바삭지도_전처리)** 노원구 바삭 점수 데이터 전처리
>
> 아래 내용은 [leaf_safety/README.md](leaf_safety/README.md)와 같습니다 (`upload.sh`가 자동으로 맞춤). 경로는 leaf_safety/ 기준입니다.

# 낙엽길 안전예보 (leaf_safety)

서울·경기 **21개 산**에서 **낙엽 때문에 생기는 산불 위험**과 **미끄러움 위험**을 날마다 계산하고, Streamlit 지도 앱으로 보여 줍니다.
(26-2 빅데이터프로그래밍 9조)

| 지수 | 범위 | 한 줄 설명 |
|---|---|---|
| 낙엽 지수 `leaf_index` | 0~1 | 낙엽활엽수림 비율 × 단풍 절정 전후 기간 가중치 |
| 산불위험지수 `ffdri` | 0~100 | 국가산불위험예보시스템 공식 산식 + 낙엽지수 항 |
| 미끄러움 지수 `slip_index` | 0~100 | 비 온 뒤 48시간 습윤 × 낙엽 × 등산로 경사 |

---

## 1. 전체 흐름

```
[1단계 구역]  s1_area_layers  →  s1_area_terrain  →  s1_area_master      (처음 한 번)
               임상도·등산로 자르기   DEM 경사·지형지수     산 기본표 21줄
                                                            │
[2단계 수집]  s2_weather (초단기실황·ASOS)  s2_forecast (단기예보)  s2_fire_official (공식 산불예보)
               매시간 쌓기                      내일·모레             하루 2번 쌓기
                                                            │
[3단계 합치기] s3_merge_daily      시간별 기상 → "산 × 하루" 한 줄
                                                            │
[4단계 점수]   s4_score            낙엽 → 산불 → 미끄러움, 내일·모레 예상
                                                            │
[5단계 검증]   s5_check_*          공식 예보와 비교, 산악사고, 경계 확인
                                                            │
[앱]           app.py              지도 + 표 (streamlit run src/app.py)
```

파일 이름 앞 번호(`s1`~`s5`)가 실행 순서입니다.

## 2. 폴더 구조

```
leaf_safety/
├── README.md            ← 지금 이 파일
├── requirements.txt     ← 설치할 패키지 (streamlit은 1.57.0 고정)
├── .streamlit/config.toml ← 앱 기본 색
├── src/                 ← 파이썬 코드
│   ├── config.py          경로·대상 산·API·점수 기준값을 한 곳에 모음 (숫자 바꿀 땐 여기만)
│   ├── utils.py           공통 함수 (저장+검산, 한글 폰트, 격자 변환)
│   ├── s1_area_layers.py  임상도 조각·등산로를 산 경계로 자르기
│   ├── s1_area_terrain.py DEM → 고도·방위·위치·경사
│   ├── s1_area_master.py  산 기본표 (좌표·임상 비율·지형지수·단풍 절정일)
│   ├── s2_weather.py      초단기실황 매시간 수집 + ASOS 빈 시간 채우기
│   ├── s2_forecast.py     단기예보 (내일·모레)
│   ├── s2_fire_official.py 산림청 공식 산불위험예보 (비교용)
│   ├── s3_merge_daily.py  하루 단위 표 만들기
│   ├── s4_score.py        점수 계산 (공식은 파일 맨 위 설명 참고)
│   ├── s5_check_fire.py   검증: 공식 산불예보 재현도·비 온 날·혼효림 민감도
│   ├── s5_check_boundary.py 검증: 산 경계 vs 자연공원 용도지구
│   ├── s5_rescue_collect.py / s5_check_rescue.py  검증: 산악사고 구조 기록
│   ├── s5_check_weights.py 검증: 팀 가중치를 바꾸면 등급이 얼마나 바뀌나 (민감도)
│   ├── app.py             Streamlit 앱
│   └── theme.py           앱 색·글꼴·위험 눈금 막대 (화면 꾸미기만)
├── run/                 ← 한 번에 돌리는 셸 스크립트
│   ├── run_all_setup.sh   처음 설치 후 1~5단계 전부
│   ├── run_daily.sh       매일: 수집 → 합치기 → 점수
│   ├── cron_hourly.sh     매시간 예약용 / cron_fire.sh  산불예보 예약용
│   └── install_cron.sh    맥 자동 예약 등록·해제
├── docs/           ← 발표 PPT, 코드 구조 공부용 워드, 가중치 근거 보고서
├── notebooks/           ← 01_결과표_구경하기.ipynb (pandas로 결과 열어 보기)
├── archive/             ← 지금은 안 쓰는 옛 코드 (공지·블로그 크롤링, v2 전처리 등)
├── data/
│   ├── raw/        원본 (임상도·등산로·DEM·단풍·용도지구)      ⚠ 용량 커서 깃허브 제외
│   ├── master/     1단계 결과 (산 경계·임상도 조각·등산로·terrain·mountain_master)
│   ├── log/        2단계 수집 기록 (weather_log, fire_log, forecast_*)
│   └── processed/  3·4단계 결과 (mountain_daily.csv ← 앱이 읽는 최종 표)
├── outputs/        검증 표·그래프
└── keys/           API 키 txt  ⚠ 절대 깃허브·단톡에 올리지 않기
```

## 3. 데이터 5분류 ↔ 코드

| 분류 | 데이터 | 쓰는 코드 |
|---|---|---|
| 1. 구역 | 1:5,000 임상도(서울·경기), 등산로(서울·경기), 산 경계(서울 도시자연공원구역 + 경기 7개 산 확장) | s1_area_layers, s1_area_master |
| 2. 낙엽 | 단풍 절정일(국립수목원), 낙엽활엽수림 비율 | s1_area_master → s4 `add_leaf` |
| 3. 산불 | 초단기실황(최고기온·습도·풍속·강우) + ASOS, DEM(고도·방위·발화지점), 임상지수(침엽10·혼효3·활엽2), 낙엽지수 | s2_weather, s1_area_terrain → s4 `add_fire` |
| 4. 미끄러움 | 초단기실황 습도 + ASOS, 48시간 강수, 등산로 DEM 경사, 낙엽지수 | s2_weather, s1_area_terrain → s4 `add_slip` |
| 5. 날씨예보 | 단기예보 (내일·모레, 강수확률) | s2_forecast → s4 `forecast_days` |

## 4. 점수 공식 (자세한 건 `src/s4_score.py` 맨 위)

**낙엽**
- 기간 가중치: 절정 14일 전~전날 0.5, 절정~42일 후 1.0, 그 외 0
- `leaf_index = 낙엽활엽수림 비율 × 기간 가중치`

**산불** — 「국가산불위험예보시스템 위험지수 산출 알고리즘 설명」(2024.07)
- 기상지수(가을) `z = 1.099 + 0.117·최고기온 − 0.069·습도 − 0.182·풍속` → 1~10 재분류 × 강우효과
  (기온·습도·풍속·강우 모두 **전날 12시~당일 12시** 24시간 값 — 공식 예보가 낮 12시 무렵 발표되므로)
- 임상지수 `FMI` = 면적 가중 (활엽 2 · 혼효 3 · 침엽 10)
- 지형지수 `TMI` = (방위 + 위치 + 고도) / 15 × 10
- `ffdri = (7·DWI + 1.5·FMI + 1.5·TMI + 1.5·LMI) × 일가중치` (LMI = 10 × leaf_index, 우리가 더한 항)
- `ffdri_base` = 낙엽 항을 뺀 공식 그대로 → 공식 예보와 상관 0.79

**미끄러움** (팀 설계, 공식 지수 아님)
- 습윤 `W = (1 − 비 그친 뒤 시간/48) × 습도/100` (48시간 강수 1mm 이상일 때)
- 경사 `S = min(평균 경사/20°, 1)`
- `slip_index = 100 × (0.6·W + 0.4·leaf_index) × (0.5 + 0.5·S)` → 25 / 50 / 75 로 4단계

## 5. 실행 방법 (맥 터미널)

```bash
cd leaf_safety
pip install -r requirements.txt
# keys/ 폴더에 kma_key.txt, fire_key.txt, gg_key.txt 넣기 (팀 내부에서만 공유)

bash run/run_all_setup.sh      # 처음 한 번: 1~5단계
bash run/run_daily.sh          # 매일: 최신 기상 받고 점수 다시 계산
streamlit run src/app.py       # 앱 열기 → 브라우저 http://localhost:8501
```

자동 예약: `bash run/install_cron.sh` (해제는 `--remove`).
⚠ 원래 `팀플/leaf_safety` 폴더에도 예약이 걸려 있으면 같은 시간에 두 번 수집됩니다. 한쪽만 쓰세요.

## 6. 최종 표 주요 열 (`data/processed/mountain_daily.csv`)

| 열 | 뜻 |
|---|---|
| `mountain_id`, `mountain_name`, `date` | 산 코드·이름·날짜 |
| `temp_max`, `hum_mean`, `wind_mean` | 그날 0~23시 최고기온 · 평균 습도 · 평균 풍속 (화면·미끄러움용) |
| `fire_temp_max`, `fire_hum_mean`, `fire_wind_mean` | 전날 12시~당일 12시 최고기온 · 평균 습도 · 평균 풍속 (산불용) |
| `rain_24h`, `rain_48h`, `hours_since_rain` | 산불용 강수(전날 12시~당일 12시), 미끄러움용 48시간 강수(당일 23시까지), 비 그친 뒤 경과 시간 |
| `broad_ratio`, `conifer_ratio`, `mixed_ratio` | 낙엽활엽수림·침엽수림·혼효림 면적 비율 |
| `fmi`, `tmi`, `slope_mean_deg` | 임상지수, 지형지수, 등산로 평균 경사 |
| `peak_date`, `days_after_peak` | 단풍 절정일, 절정 후 경과일 |
| `leaf_index`, `leaf_level` | 낙엽 지수, 등급 |
| `dwi`, `lmi`, `ffdri_base`, `ffdri`, `ffdri_level` | 기상지수, 낙엽지수, 공식 산식 지수, 우리 지수, 등급 |
| `fire_index`, `fire_grade` | 산림청 공식 산불위험지수 (비교용) |
| `slip_wet`, `slip_slope`, `slip_index`, `slip_level` | 습윤·경사 요소, 미끄러움 지수, 등급 |

## 7. 한계 (발표 때 함께 적기)

- 공식 시스템은 시간·100m 격자로 계산하지만 우리는 **산마다 하루 값** 하나로 계산
- 초단기실황·공식 산불예보는 API가 지난 값을 다시 주지 않아 **직접 쌓은 날부터만** 있음 (그 전은 ASOS)
- 개운산·까치산·낙산·남산·영축산은 등산로 원본이 없어 산 전체 평균 경사 사용
- 미끄러움 지수 가중치와 낙엽지수 항(1.5배)은 팀 가정
