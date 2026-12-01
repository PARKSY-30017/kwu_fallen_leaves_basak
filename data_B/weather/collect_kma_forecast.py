#!/usr/bin/env python3
"""Collect Seoul mountain short-term forecasts from the KMA public API.

The service key is read from KMA_SERVICE_KEY. Raw HTTP bodies and request URLs
are never written to disk or printed, because the service key may occur in them.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ENDPOINT = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
CATEGORIES = ["TMP", "TMN", "TMX", "SKY", "PTY", "PCP", "POP", "REH", "WSD", "VEC", "UUU", "VVV", "SNO", "WAV"]
FORECAST_FIELDS = [
    "mountain_id", "mountain_name", "latitude", "longitude", "nx", "ny", "grid_id",
    "requested_base_date", "requested_base_time", "response_base_date", "response_base_time",
    "fcst_date", "fcst_time", "retrieved_at", "request_status", "http_status", "result_code", "result_message",
    *CATEGORIES,
]
STATUS_FIELDS = [
    "grid_id", "nx", "ny", "requested_base_date", "requested_base_time", "retrieved_at",
    "request_status", "http_status", "result_code", "result_message", "total_count", "returned_count",
    "transport_exception_type", "transport_error_message",
]


def latest_issue(now: datetime, lag_minutes: int) -> tuple[str, str, datetime]:
    cutoff = now - timedelta(minutes=lag_minutes)
    for day_offset in range(2):
        date = cutoff.date() - timedelta(days=day_offset)
        for hour in (23, 20, 17, 14, 11, 8, 5, 2):
            candidate = datetime(date.year, date.month, date.day, hour, tzinfo=now.tzinfo)
            if candidate <= cutoff:
                return candidate.strftime("%Y%m%d"), candidate.strftime("%H%M"), cutoff
    raise RuntimeError("최근 KMA 발표 회차를 계산하지 못했습니다.")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict[str, object]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def safe_message(value: object, key: str) -> str:
    text = str(value or "")
    if key:
        text = text.replace(key, "[REDACTED]")
        text = text.replace(urllib.parse.quote(key, safe=""), "[REDACTED]")
    return text


def request_grid(key: str, grid: dict[str, str], base_date: str, base_time: str, timeout: int) -> dict[str, object]:
    params = {
        "serviceKey": key, "numOfRows": "9999", "pageNo": "1", "dataType": "JSON",
        "base_date": base_date, "base_time": base_time, "nx": grid["nx"], "ny": grid["ny"],
    }
    request = urllib.request.Request(ENDPOINT + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "kwu-fallen-leaves-basak/1.0"})
    retrieved = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    http_status: object = ""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            http_status = response.status
            payload = json.loads(response.read().decode("utf-8-sig"))
    except urllib.error.HTTPError as exc:
        # Do not print or persist the URL or response body; either can echo a key.
        return {"retrieved_at": retrieved, "http_status": exc.code, "result_code": "", "result_message": "HTTP request failed; response body omitted", "total_count": 0, "items": [], "request_status": "http_error", "transport_exception_type": "", "transport_error_message": ""}
    except urllib.error.URLError as exc:
        reason = exc.reason
        safe_type = type(reason).__name__
        return {"retrieved_at": retrieved, "http_status": http_status, "result_code": "", "result_message": "", "total_count": 0, "items": [], "request_status": "transport_error", "transport_exception_type": safe_type, "transport_error_message": "Network request failed; details omitted"}
    except (TimeoutError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        return {"retrieved_at": retrieved, "http_status": http_status, "result_code": "", "result_message": "", "total_count": 0, "items": [], "request_status": "transport_error" if isinstance(exc, (TimeoutError, OSError)) else "unrecognized_response", "transport_exception_type": type(exc).__name__, "transport_error_message": "Request or response parsing failed; details omitted"}

    response = payload.get("response") or {}
    header = response.get("header") or {}
    body = response.get("body") or {}
    items_node = (body.get("items") or {}).get("item") or []
    items = items_node if isinstance(items_node, list) else [items_node]
    code = str(header.get("resultCode") or "")
    total = int(body.get("totalCount") or 0)
    if 200 <= int(http_status) < 300 and code == "00":
        status = "success" if items and len(items) >= total else ("no_data" if not items else "incomplete_response")
    else:
        status = "api_error"
    return {
        "retrieved_at": retrieved, "http_status": http_status, "result_code": code,
        "result_message": safe_message(header.get("resultMsg"), key), "total_count": total,
        "items": items, "request_status": status, "transport_exception_type": "", "transport_error_message": "",
    }


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unique-grids", type=Path, default=root / "../trails/qa_corrected_no_m003/seoul_kma_unique_grids_21.csv")
    parser.add_argument("--mountain-lookup", type=Path, default=root / "../trails/qa_corrected_no_m003/seoul_kma_grid_lookup_21.csv")
    parser.add_argument("--output-dir", type=Path, default=root / "runs")
    parser.add_argument("--issue-lag-minutes", type=int, default=10)
    parser.add_argument("--timeout-seconds", type=int, default=30)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    key = os.environ.get("KMA_SERVICE_KEY", "").strip()
    if not key:
        raise SystemExit("KMA_SERVICE_KEY 환경변수가 없습니다. API 요청은 수행하지 않았습니다.")
    grids, mountains = read_csv(args.unique_grids), read_csv(args.mountain_lookup)
    grid_ids = sorted({r.get("grid_id", "") for r in grids})
    lookup_ids = sorted({r.get("grid_id", "") for r in mountains})
    if len(grids) != 14 or len(mountains) != 21 or grid_ids != lookup_ids or any(r.get("mountain_id") == "M003" for r in mountains):
        raise SystemExit("입력 검증 실패: 고유 격자 14개, 산 연결 21행, M003 제외가 필요합니다.")

    now = datetime.now(ZoneInfo("Asia/Seoul"))
    base_date, base_time, cutoff = latest_issue(now, args.issue_lag_minutes)
    run_name = now.strftime("%Y%m%d_%H%M%S")
    run_dir = args.output_dir / run_name
    suffix = 1
    while run_dir.exists():
        run_dir = args.output_dir / f"{run_name}_{suffix}"
        suffix += 1
    run_dir.mkdir(parents=True, exist_ok=False)

    by_grid = {r["grid_id"]: r for r in grids}
    results: dict[str, dict[str, object]] = {}
    first_id = sorted(by_grid)[0]
    first = request_grid(key, by_grid[first_id], base_date, base_time, args.timeout_seconds)
    results[first_id] = first
    if first["request_status"] == "success":
        for grid_id in sorted(by_grid):
            if grid_id != first_id:
                results[grid_id] = request_grid(key, by_grid[grid_id], base_date, base_time, args.timeout_seconds)

    forecast_rows: list[dict[str, object]] = []
    lookup_by_grid: dict[str, list[dict[str, str]]] = {}
    for mountain in mountains:
        lookup_by_grid.setdefault(mountain["grid_id"], []).append(mountain)
    for grid_id, mountain_rows in lookup_by_grid.items():
        response = results.get(grid_id)
        status = str(response["request_status"]) if response else ("request_not_made" if first["request_status"] == "success" else "sample_grid_failed_no_bulk_requests")
        for mountain in mountain_rows:
            base = {k: mountain.get(k, "") for k in ("mountain_id", "mountain_name", "latitude", "longitude", "nx", "ny", "grid_id")}
            common = {
                **base, "requested_base_date": base_date, "requested_base_time": base_time,
                "retrieved_at": response.get("retrieved_at", "") if response else "", "request_status": status,
                "http_status": response.get("http_status", "") if response else "",
                "result_code": response.get("result_code", "") if response else "",
                "result_message": response.get("result_message", "") if response else "",
            }
            if not response or status != "success":
                forecast_rows.append({**common, "response_base_date": "", "response_base_time": "", "fcst_date": "", "fcst_time": "", **{c: "" for c in CATEGORIES}})
                continue
            time_groups: dict[tuple[str, str], dict[str, str]] = {}
            for item in response["items"]:
                t = (str(item.get("fcstDate", "")), str(item.get("fcstTime", "")))
                time_groups.setdefault(t, {})[str(item.get("category", ""))] = str(item.get("fcstValue", ""))
            item_lookup = {(str(i.get("fcstDate", "")), str(i.get("fcstTime", ""))): i for i in response["items"]}
            for (date, time), values in sorted(time_groups.items()):
                first_item = item_lookup[(date, time)]
                forecast_rows.append({**common,
                    "response_base_date": str(first_item.get("baseDate", "")), "response_base_time": str(first_item.get("baseTime", "")),
                    "fcst_date": date, "fcst_time": time, **values})

    status_rows = []
    for grid_id, grid in sorted(by_grid.items()):
        response = results.get(grid_id)
        status = str(response["request_status"]) if response else "sample_grid_failed_no_bulk_requests"
        status_rows.append({"grid_id": grid_id, "nx": grid["nx"], "ny": grid["ny"], "requested_base_date": base_date,
            "requested_base_time": base_time, "retrieved_at": response.get("retrieved_at", "") if response else "",
            "request_status": status, "http_status": response.get("http_status", "") if response else "",
            "result_code": response.get("result_code", "") if response else "", "result_message": response.get("result_message", "") if response else "",
            "total_count": response.get("total_count", "") if response else "", "returned_count": len(response.get("items", [])) if response else "",
            "transport_exception_type": response.get("transport_exception_type", "") if response else "",
            "transport_error_message": response.get("transport_error_message", "") if response else ""})
    extra_categories = sorted({str(item.get("category", "")) for result in results.values() for item in result.get("items", [])} - set(CATEGORIES) - {""})
    write_csv(run_dir / "seoul_mountain_forecast.csv", forecast_rows, FORECAST_FIELDS + extra_categories)
    write_csv(run_dir / "grid_request_status.csv", status_rows, STATUS_FIELDS)
    metadata = {"run_id": run_dir.name, "created_at": now.isoformat(timespec="seconds"), "requested_base_date": base_date,
        "requested_base_time": base_time, "availability_cutoff_kst": cutoff.isoformat(timespec="seconds"),
        "availability_lag_minutes": args.issue_lag_minutes, "unique_grid_count": len(grids), "mountain_count": len(mountains),
        "sample_grid_id": first_id, "sample_request_status": first["request_status"], "bulk_requests_started": first["request_status"] == "success"}
    (run_dir / "run_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"실행 폴더: {run_dir}")
    print(f"발표 회차: {base_date} {base_time} KST; 요청 격자: {len(results)}/{len(grids)}; 산별 예보 행: {len(forecast_rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
