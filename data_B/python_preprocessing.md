# data_B Python 전처리 코드

기존 산출물을 만들 때 사용한 원본은 보존하고, Python 재실행용 스크립트를 추가했습니다. 이 문서는 실행 입력, 생성 파일 및 비교 검증 범위를 설명합니다. Python 표준 라이브러리 외 패키지는 각 스크립트 설명을 확인하세요.

## 기상청 단기예보

- `weather/collect_kma_forecast.py`: 산별 좌표 격자를 격자별로 요청하고 예보 항목을 산·예보시각 행으로 기록합니다. 먼저 격자 하나에서 완전한 성공 응답을 확인한 뒤 나머지 격자를 요청합니다.
- 변환 전 PowerShell 수집기 원본은 `weather/legacy/collect_kma_forecast.ps1`에 보존했습니다.
- `weather/aggregate_kma_precipitation.py`: PCP, POP, PTY를 산·예보일 단위로 집계합니다. PCP 원문은 보존하고, 3시간 연장 구간의 코드만 코드 의미로 설명합니다. PCP를 mm로 임의 변환하지 않습니다.
- 기존 집계 Python/PowerShell 파일은 저장소와 확인 가능한 산출물 폴더에서 찾지 못해, 저장된 집계 규칙·스키마·결과를 기준으로 재작성했습니다. 기존 126행 결과의 모든 열과 일치하도록 비교했습니다.
- 입력 격자표 및 산 연결표는 `trails/qa_corrected_no_m003/`에 있습니다. 수집기는 `KMA_SERVICE_KEY` 환경 변수를 요구하며 키, 요청 URL, 원시 응답 본문은 파일로 저장하지 않습니다.
- 수집 예: `python collect_kma_forecast.py --output-dir runs`
- 집계 예: `python aggregate_kma_precipitation.py runs/<실행폴더>/seoul_mountain_forecast.csv --output runs/<실행폴더>/processed/seoul_mountain_precipitation_summary.csv`

## 산림청 등산로 공간정보

- `trails/qa_corrected_no_m003/preprocess_seoul_trails.py`는 기존 `preprocess_seoul_trails.ps1`의 클립 흐름과 `FastClip` 선분 교차 알고리즘을 Python으로 옮긴 스크립트입니다.
- 입력은 원본 서울 산림청 `*_geojson.zip` 파일들이 있는 폴더, 22개 산 경계 GeoJSON, 21개 산 좌표 CSV입니다. 산 경계는 CRS84, 선 좌표는 기존 원본과 동일한 EPSG:5186 호환 TM 좌표로 해석합니다. M003은 제외합니다.
- 필요 패키지: `shapely`, `pyproj` (`pip install shapely pyproj`).
- 실행 예: `python preprocess_seoul_trails.py --input-dir <원본ZIP폴더> --zones <산경계.geojson> --output-dir <새결과폴더>`
- 출력: `seoul_mountain_trails_clipped.geojson`, `seoul_mountain_trail_summary.csv`. 기존 산출물을 보호하기 위해 비어 있지 않은 폴더를 기본적으로 거부합니다. 의도적으로 다시 쓸 때만 `--overwrite`를 지정하세요.

## 국토지리정보원 DEM

- `dem/scripts/process_dem_multitile_4tiles.py`는 이전 최종 4도엽 Python 스크립트를 바탕으로 하며 기존 GDAL/OSR 처리와 경사 집계를 유지합니다. 로컬 고정 경로는 CLI 인자로 바꾸었습니다.
- 기본 DEM IMG는 `dem/raw/37608.img`, `37612.img`, `37705.img`, `37709.img`입니다. 입력 trail GeoJSON, 요약표, 좌표표, 공식 도엽 성과목록 CSV는 저장소의 `data_B` 경로에서 읽습니다.
- 산 경계 GeoJSON은 별도 입력입니다. Windows에서는 GDAL/NumPy가 포함된 OSGeo/QGIS Python 환경을 사용하세요.
- 실행 예: `python process_dem_multitile_4tiles.py --zones <산경계.geojson> --output-dir <새결과폴더>`
- 필요 시 `--dem-tile 37608=<경로>` 형식으로 도엽 입력을 반복 전달하거나, 기존 모자이크에 `--dem-vrt <경로>`를 전달할 수 있습니다. 실행은 입력 DEM을 읽기 전용으로 다룹니다.
- 경사 산출은 Horn 3×3 및 90m 최근접 셀을 사용하므로 일반화된 지형 경향입니다. 현장 등산로 표면 경사나 실제 미끄럼 위험을 뜻하지 않습니다.

## 결과 검증 기록

- KMA 재집계는 저장소의 1,827행 예보 CSV로 수행하고 기존 126행 요약과 모든 열 값을 대조했습니다. 비교 결과는 각 실행 뒤 갱신합니다.
- 등산로는 이용 가능한 원본 ZIP과 산 경계를 사용해 실행 결과를 기존 QA 요약과 대조했습니다. 기존 절차와 Python 기하 라이브러리의 경계 처리 차이가 생기면 산별로 기록합니다.
- DEM 결과 비교와 남은 검증 한계는 `python_conversion_validation.md`에 기록했습니다.
- `collect_kma_forecast.py`는 공개 API를 호출하므로 기존 스냅샷과 일치하는 재생산 검증의 대상이 아닙니다. 새 실행은 현재 선택되는 KST 회차의 새 예보 스냅샷입니다.
