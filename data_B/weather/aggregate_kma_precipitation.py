#!/usr/bin/env python3
"""Aggregate a KMA village forecast CSV into mountain/day precipitation summaries.

PCP is preserved as published text. In particular, extension-period numeric
codes are not silently converted to mm/h; POP is interpreted only as an integer
percentage and PTY as the documented precipitation-type code.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

FIELDS = [
    "mountain_id", "mountain_name", "forecast_date", "forecast_row_count",
    "PCP_by_time", "POP_by_time", "daily_max_POP_percent",
    "forecast_precipitation_signal", "PTY_by_time", "missing_PCP_count",
    "missing_POP_count", "missing_PTY_count", "uninterpreted_PCP_count",
    "uninterpreted_POP_count", "uninterpreted_PTY_count",
]
PTY_MEANINGS = {"0": "강수 없음", "1": "비", "2": "비/눈", "3": "눈", "4": "소나기"}
NO_PRECIP = {"0", "강수없음", "없음", "적설없음"}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def aggregate(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    groups: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        if row.get("request_status") != "success":
            continue
        date = (row.get("fcst_date") or "").strip()
        mid = (row.get("mountain_id") or "").strip()
        if mid and date:
            groups[(mid, date)].append(row)

    result: list[dict[str, str]] = []
    for (mid, date), day_rows in sorted(groups.items(), key=lambda x: (x[0][0], x[0][1])):
        day_rows.sort(key=lambda r: (r.get("fcst_time") or "", r.get("grid_id") or ""))
        name = next((r.get("mountain_name", "") for r in day_rows if r.get("mountain_name")), "")
        issue_dates = [r.get("requested_base_date", "") for r in day_rows if r.get("requested_base_date")]
        extension_period = False
        if issue_dates:
            issue_day = datetime.strptime(min(issue_dates), "%Y%m%d").date()
            forecast_day = datetime.strptime(date, "%Y%m%d").date()
            extension_period = forecast_day >= issue_day + timedelta(days=4)
        pcp_entries, pop_entries, pty_entries = [], [], []
        pcp_missing = pop_missing = pty_missing = 0
        pcp_unparsed = pop_unparsed = pty_unparsed = 0
        pop_values: list[int] = []
        pcp_signal = pty_signal = pop_signal = False
        unknown_signal = False
        for row in day_rows:
            time = (row.get("fcst_time") or "").strip()
            pcp = (row.get("PCP") or "").strip()
            pop = (row.get("POP") or "").strip()
            pty = (row.get("PTY") or "").strip()

            if not pcp:
                pcp_missing += 1
            else:
                entry = {"time": time, "raw": pcp}
                if pcp in {"0", "1", "2", "3"} and extension_period:
                    entry["interpretation"] = {
                        "0": "연장 구간 코드: 강수 없음",
                        "1": "연장 구간 코드: 약한 비 (시간당 3mm 미만)",
                        "2": "연장 구간 코드: 보통 비 (시간당 3~15mm 미만)",
                        "3": "연장 구간 코드: 강한 비 (시간당 15mm 이상)",
                    }[pcp]
                    pcp_signal |= pcp != "0"
                elif pcp.isdigit():
                    entry["interpretation"] = "미해석: 원문 보존"
                    pcp_unparsed += 1
                    unknown_signal = True
                elif pcp in NO_PRECIP:
                    entry["interpretation"] = "문자 원문: 강수없음" if pcp == "강수없음" else "문자 원문: 강수 없음"
                else:
                    pcp_unparsed += 1
                    unknown_signal = True
                if pcp not in NO_PRECIP and pcp not in {"0"}:
                    pcp_signal = True
                pcp_entries.append(entry)

            if not pop:
                pop_missing += 1
            else:
                entry = {"time": time, "raw": pop}
                try:
                    value = int(pop)
                    if not 0 <= value <= 100:
                        raise ValueError
                    entry["percent"] = value
                    pop_values.append(value)
                    pop_signal |= value > 0
                except ValueError:
                    pop_unparsed += 1
                    unknown_signal = True
                pop_entries.append(entry)

            if not pty:
                pty_missing += 1
            else:
                entry = {"time": time, "raw": pty}
                if pty in PTY_MEANINGS:
                    entry["meaning"] = PTY_MEANINGS[pty]
                    pty_signal |= pty != "0"
                else:
                    pty_unparsed += 1
                    unknown_signal = True
                pty_entries.append(entry)

        has_missing = pcp_missing + pop_missing + pty_missing > 0
        if pcp_signal or pty_signal or pop_signal:
            signal = "예보상 강수 신호 있음"
        elif not has_missing and not unknown_signal:
            signal = "예보상 강수 신호 없음"
        else:
            signal = "확인 불가"
        result.append({
            "mountain_id": mid,
            "mountain_name": name,
            "forecast_date": date,
            "forecast_row_count": str(len(day_rows)),
            "PCP_by_time": json.dumps(pcp_entries, ensure_ascii=False, separators=(",", ":")),
            "POP_by_time": json.dumps(pop_entries, ensure_ascii=False, separators=(",", ":")),
            "daily_max_POP_percent": str(max(pop_values)) if pop_values else "",
            "forecast_precipitation_signal": signal,
            "PTY_by_time": json.dumps(pty_entries, ensure_ascii=False, separators=(",", ":")),
            "missing_PCP_count": str(pcp_missing),
            "missing_POP_count": str(pop_missing),
            "missing_PTY_count": str(pty_missing),
            "uninterpreted_PCP_count": str(pcp_unparsed),
            "uninterpreted_POP_count": str(pop_unparsed),
            "uninterpreted_PTY_count": str(pty_unparsed),
        })
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("forecast_csv", type=Path, help="Collector output seoul_mountain_forecast.csv")
    parser.add_argument("--output", type=Path, required=True, help="Output summary CSV path")
    args = parser.parse_args()
    rows = aggregate(read_csv(args.forecast_csv))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"요약 행: {len(rows)}")
    print(f"출력: {args.output}")


if __name__ == "__main__":
    main()
