# 서울 산별 등산로 공간자료: M003 제외 파생본

## 대상 목록 변경

최종 분석 대상은 21개 산(M001–M022에서 M003 제외)이다. A가 M003 구산을 대상 산 목록의 오류로 확인해 제외했다. 자료 부족이나 공간 교차 0건 때문이 아니다. 기존 수정본에서 M003은 원본 선 6개가 구역과 교차해 클립 8개가 있었고, 기존 산별 요약 길이는 333.320m였다. GeoJSON 피처별 반올림 길이 합계는 333.326m로, 집계 반올림 차이는 0.006m다.

## 재계산 결과

- 대상 산: 21개
- 클리핑 GeoJSON 피처 및 클립 구간: 1880개
- 산별 원본 선-산 조합 합계: 1677개
- 클립 길이: 251368.354m (251.368354km)
- 고유 원본 선 키(원본 산 코드+구간 ID): 1,674개
- 좌표·격자 연결표 행: 21개 / 21개
- 고유 KMA 격자: 14개
- 공간 교차 0개 산: 5개 (M001 개운산, M004 까치산, M005 낙산, M006 남산, M016 영축산)

## 산별 요약

| 산 ID | 산 이름 | 원본 선-산 조합 | 클립 구간 | 클립 길이(m) | QA 상태 |
|---|---|---:|---:|---:|---|
| M001 | 개운산 | 0 | 0 | 0.000 | zero_spatial_intersection |
| M002 | 관악산 | 257 | 303 | 70651.254 | spatial_intersection |
| M004 | 까치산 | 0 | 0 | 0.000 | zero_spatial_intersection |
| M005 | 낙산 | 0 | 0 | 0.000 | zero_spatial_intersection |
| M006 | 남산 | 0 | 0 | 0.000 | zero_spatial_intersection |
| M007 | 대모산 | 84 | 95 | 22896.802 | spatial_intersection |
| M008 | 배봉산 | 16 | 16 | 939.598 | spatial_intersection |
| M009 | 봉산 | 251 | 279 | 21130.607 | spatial_intersection |
| M010 | 봉제산 | 37 | 43 | 4011.665 | spatial_intersection |
| M011 | 북악산 | 3 | 4 | 356.110 | spatial_intersection |
| M012 | 북한산 | 188 | 202 | 22060.826 | spatial_intersection |
| M013 | 불암산 | 13 | 21 | 7016.033 | spatial_intersection |
| M014 | 수락산 | 50 | 57 | 23553.095 | spatial_intersection |
| M015 | 안산 | 465 | 482 | 31556.254 | spatial_intersection |
| M016 | 영축산 | 0 | 0 | 0.000 | zero_spatial_intersection |
| M017 | 용마산 | 211 | 247 | 26356.727 | spatial_intersection |
| M018 | 우면산 | 15 | 25 | 4057.622 | spatial_intersection |
| M019 | 인능산 | 1 | 2 | 770.067 | spatial_intersection |
| M020 | 인왕산 | 69 | 79 | 11810.641 | spatial_intersection |
| M021 | 청계산 | 1 | 5 | 2372.149 | spatial_intersection |
| M022 | 초안산 | 16 | 20 | 1828.904 | spatial_intersection |

## 합계 검증

GeoJSON 피처 수 1880개와 요약 CSV 클립 구간 합계 1880개가 일치한다. GeoJSON 피처 속성 길이 합계 251368.354m와 요약 CSV 산별 길이 합계 251368.354m가 일치한다. 요약·QA·좌표·격자 연결 CSV는 각 21행이며 M003이 없고, GeoJSON에도 M003 피처가 없다. QA 상태가 consistent가 아닌 행은 0개다. 좌표표는 원본 CSV에서, 격자 연결표는 프로젝트 로컬 표에서 파생했다. 격자별 고유 산 수와 공유 산 이름은 21개 산 기준으로 다시 계산했다. KMA API 호출 및 인증키 접근은 없었다.

## 산출물

- seoul_mountain_trails_clipped.geojson
- seoul_mountain_trail_summary.csv
- seoul_trail_spatial_qa_by_mountain.csv
- seoul_mountain_weather_coordinates_21.csv
- seoul_kma_grid_lookup_21.csv
- seoul_kma_unique_grids_21.csv
- seoul_trail_spatial_qa.md
- seoul_trail_spatial_preprocessing.md
- preprocess_seoul_trails.ps1: M003 제외와 새 출력 폴더를 반영한 재실행용 파생 스크립트

프로젝트 루트에는 별도 앱 산 목록 설정이 없었다. 기존 전처리 스크립트는 과거 결과 패키지로 보존하고, 새 폴더에 M003 제외와 새 출력 경로를 반영한 복사본을 두었다. 기존 qa_corrected 결과와 원본 자료는 변경하지 않았다.
