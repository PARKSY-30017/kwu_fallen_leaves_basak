#!/usr/bin/env python3
"""Clip Seoul forest trail archive features to 21 mountain zones (M003 excluded).

Inputs are the original forest-trail *_geojson.zip archives, the 22-zone GeoJSON,
and the 21-row representative-coordinate CSV. Results are written to a new
output directory; existing outputs are never overwritten by default.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from pyproj import Transformer
from shapely.geometry import LineString, MultiLineString, shape, mapping
from shapely.ops import transform as transform_geometry

TARGET_CRS = "EPSG:5186"
TO_TM = Transformer.from_crs("EPSG:4326", TARGET_CRS, always_xy=True)
TO_WGS84 = Transformer.from_crs(TARGET_CRS, "OGC:CRS84", always_xy=True)
FIELDS = ["mountain_id", "mountain_name", "matched_route_features", "matched_source_segments", "clipped_parts", "clipped_length_m", "source_mountain_names", "source_mountain_codes", "match_status", "latitude", "longitude", "kma_nx", "kma_ny"]


def load_zones(path: Path) -> list[dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    zones = []
    for feature in doc.get("features", []):
        props = feature.get("properties") or {}
        mid = str(props.get("mountain_id", ""))
        if not mid or mid == "M003":
            continue
        geometry = shape(feature["geometry"])
        if geometry.geom_type not in ("Polygon", "MultiPolygon") or geometry.is_empty or not geometry.is_valid:
            raise ValueError(f"유효하지 않은 산 경계: {mid}")
        zones.append({"id": mid, "name": str(props.get("mountain_name", "")), "wgs": geometry, "tm": transform_geometry(TO_TM.transform, geometry)})
    if len(zones) != 21 or len({z["id"] for z in zones}) != 21:
        raise ValueError(f"M003 제외 산 경계 21개가 필요합니다. 발견: {len(zones)}")
    return sorted(zones, key=lambda z: z["id"])


def coordinate_rows(path: Path) -> dict[str, dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return {r["mountain_id"]: r for r in rows if r.get("mountain_id") and r["mountain_id"] != "M003"}


def feature_collections(input_dir: Path) -> Iterable[tuple[str, dict[str, Any]]]:
    archives = sorted(input_dir.glob("*_geojson.zip"))
    if not archives:
        raise FileNotFoundError(f"*_geojson.zip 원본이 없습니다: {input_dir}")
    for archive in archives:
        # Match the original collector's Seoul archive filter.
        if not archive.stem.startswith("11"):
            continue
        with zipfile.ZipFile(archive) as zf:
            for name in sorted(zf.namelist()):
                if not name.lower().endswith((".json", ".geojson")):
                    continue
                try:
                    doc = json.loads(zf.read(name).decode("utf-8-sig"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ValueError(f"압축 내부 JSON을 읽지 못했습니다: {archive.name}/{name}") from exc
                # The original Forest Service archive uses Esri's JSON schema.
                if doc.get("geometryType") == "esriGeometryPolyline":
                    for feature in doc.get("features", []):
                        yield archive.name, feature
                elif doc.get("type") == "FeatureCollection":
                    for feature in doc.get("features", []):
                        yield archive.name, feature


def route_paths(feature: dict[str, Any]) -> list[LineString]:
    geom = feature.get("geometry") or {}
    raw_paths = geom.get("paths")
    if raw_paths is None:
        g = shape(geom)
        if g.geom_type == "LineString":
            return [g]
        if g.geom_type == "MultiLineString":
            return list(g.geoms)
        return []
    result = []
    for raw in raw_paths:
        coords = []
        for point in raw:
            if isinstance(point, str):
                pair = point.split()
            else:
                pair = point
            if len(pair) >= 2:
                coords.append((float(pair[0]), float(pair[1])))
        if len(coords) >= 2:
            result.append(LineString(coords))
    return result


def line_parts(geom: Any) -> Iterable[LineString]:
    if geom.is_empty:
        return
    if geom.geom_type == "LineString":
        yield geom
    elif geom.geom_type == "MultiLineString" or geom.geom_type == "GeometryCollection":
        for part in geom.geoms:
            yield from line_parts(part)


def densify(line: LineString, step_m: float = 5.0) -> LineString:
    coords = list(line.coords)
    dense = [coords[0]]
    for start, end in zip(coords, coords[1:]):
        distance = math.hypot(end[0] - start[0], end[1] - start[1])
        count = max(1, math.ceil(distance / step_m))
        for index in range(1, count + 1):
            t = index / count
            dense.append((start[0] + t * (end[0] - start[0]), start[1] + t * (end[1] - start[1])))
    return LineString(dense)


def coord_key(line: LineString) -> str:
    return ";".join(f"{x:.8f},{y:.8f}" for x, y in line.coords)


def polygon_parts(geometry: Any) -> list[list[list[tuple[float, float]]]]:
    polygons = [geometry] if geometry.geom_type == "Polygon" else list(geometry.geoms)
    return [[list(ring.coords) for ring in [polygon.exterior, *polygon.interiors]] for polygon in polygons]


def cross(ax: float, ay: float, bx: float, by: float) -> float:
    return ax * by - ay * bx


def ring_contains(x: float, y: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    for i, point in enumerate(ring):
        previous = ring[i - 1]
        x1, y1 = point
        x2, y2 = previous
        cross_value = (x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)
        if abs(cross_value) < 1e-7 and min(x1, x2) - 1e-7 <= x <= max(x1, x2) + 1e-7 and min(y1, y2) - 1e-7 <= y <= max(y1, y2) + 1e-7:
            return True
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def in_polygon(x: float, y: float, polygon: list[list[tuple[float, float]]]) -> bool:
    if not polygon or not ring_contains(x, y, polygon[0]):
        return False
    return not any(ring_contains(x, y, hole) for hole in polygon[1:])


def fast_clip(path: list[tuple[float, float]], polygons: list[list[list[tuple[float, float]]]]) -> list[LineString]:
    """Port of the C# FastClip routine in the preserved PowerShell source."""
    result: list[LineString] = []
    current: list[tuple[float, float]] = []
    for p0, p1 in zip(path, path[1:]):
        x0, y0 = p0
        dx, dy = p1[0] - x0, p1[1] - y0
        if abs(dx) + abs(dy) < 1e-10:
            continue
        minx, maxx = sorted((x0, x0 + dx)); miny, maxy = sorted((y0, y0 + dy))
        ts = [0.0, 1.0]
        for polygon in polygons:
            for ring in polygon:
                for a, b in zip(ring, ring[1:]):
                    if max(a[0], b[0]) < minx or min(a[0], b[0]) > maxx or max(a[1], b[1]) < miny or min(a[1], b[1]) > maxy:
                        continue
                    ex, ey = b[0] - a[0], b[1] - a[1]
                    den, qx, qy = cross(dx, dy, ex, ey), a[0] - x0, a[1] - y0
                    if abs(den) > 1e-12:
                        t = cross(qx, qy, ex, ey) / den
                        u = cross(qx, qy, dx, dy) / den
                        if -1e-10 <= t <= 1 + 1e-10 and -1e-10 <= u <= 1 + 1e-10:
                            ts.append(max(0.0, min(1.0, t)))
                    elif abs(cross(qx, qy, dx, dy)) < 1e-7:
                        dd = dx * dx + dy * dy
                        ts.append(max(0.0, min(1.0, (qx * dx + qy * dy) / dd)))
                        rx, ry = b[0] - x0, b[1] - y0
                        ts.append(max(0.0, min(1.0, (rx * dx + ry * dy) / dd)))
        ts.sort()
        unique = []
        for t in ts:
            if not unique or abs(t - unique[-1]) > 1e-10:
                unique.append(t)
        for t0, t1 in zip(unique, unique[1:]):
            if t1 - t0 < 1e-12:
                continue
            tm = (t0 + t1) / 2
            inside = any(in_polygon(x0 + tm * dx, y0 + tm * dy, polygon) for polygon in polygons)
            c0, c1 = (x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy)
            if inside:
                if not current:
                    current.append(c0)
                elif abs(current[-1][0] - c0[0]) > 1e-6 or abs(current[-1][1] - c0[1]) > 1e-6:
                    if len(current) >= 2:
                        result.append(LineString(current))
                    current = [c0]
                current.append(c1)
            elif current:
                if len(current) >= 2:
                    result.append(LineString(current))
                current = []
    if len(current) >= 2:
        result.append(LineString(current))
    return result


def clip_each_polygon(path: list[tuple[float, float]], polygons: list[list[list[tuple[float, float]]]]) -> list[LineString]:
    pieces = []
    for polygon in polygons:
        pieces.extend(fast_clip(path, [polygon]))
    return pieces


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True, help="Folder containing original Seoul *_geojson.zip archives")
    parser.add_argument("--zones", type=Path, required=True, help="Mountain-zone GeoJSON with mountain_id and mountain_name")
    parser.add_argument("--coordinates", type=Path, default=Path(__file__).with_name("seoul_mountain_weather_coordinates_21.csv"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true", help="Replace generated outputs in the chosen output directory")
    args = parser.parse_args()
    if args.output_dir.exists() and any(args.output_dir.iterdir()) and not args.overwrite:
        raise SystemExit(f"출력 폴더가 비어 있지 않습니다: {args.output_dir} (덮어쓰려면 --overwrite)")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    zones = load_zones(args.zones)
    coords = coordinate_rows(args.coordinates)
    stats = {z["id"]: {"matched_route_features": 0, "matched_source_segments": 0, "clipped_parts": 0, "clipped_length_m": 0.0, "names": set(), "codes": set()} for z in zones}
    features_out = []
    source_total = 0

    for archive_name, feature in feature_collections(args.input_dir):
        source_total += 1
        attrs = feature.get("attributes", feature.get("properties", {})) or {}
        source_code = str(attrs.get("MNTN_CODE", ""))
        source_name = str(attrs.get("MNTN_NM", ""))
        source_id = str(attrs.get("PMNTN_SN", ""))
        paths = route_paths(feature)
        if not paths:
            continue
        # The Forest Service Esri polyline archive used by the original script
        # stores coordinates in the local ITRF2000 TM grid (EPSG:5186-compatible).
        # The mountain-zone file is CRS84 and is projected once in load_zones().
        projected_paths = paths
        for zone in zones:
            zone_bounds = zone["tm"].bounds
            if not any(not (p.bounds[2] < zone_bounds[0] or p.bounds[0] > zone_bounds[2] or p.bounds[3] < zone_bounds[1] or p.bounds[1] > zone_bounds[3]) for p in projected_paths):
                continue
            zone_polygons_tm = polygon_parts(zone["tm"])
            zone_polygons_wgs = polygon_parts(zone["wgs"])
            clipped = []
            for path in projected_paths:
                clipped.extend(clip_each_polygon(list(path.coords), zone_polygons_tm))
            final_parts: dict[str, tuple[LineString, LineString]] = {}
            for part in clipped:
                wgs_densified = transform_geometry(TO_WGS84.transform, densify(part))
                # Preserve the original workflow's final geographic clip.
                for geographic_part in clip_each_polygon(list(wgs_densified.coords), zone_polygons_wgs):
                    if len(geographic_part.coords) < 2:
                        continue
                    key = coord_key(geographic_part)
                    if key not in final_parts:
                        tm_part = transform_geometry(TO_TM.transform, geographic_part)
                        final_parts[key] = (geographic_part, tm_part)
            if not final_parts:
                continue
            st = stats[zone["id"]]
            st["matched_route_features"] += 1
            st["matched_source_segments"] += 1
            st["clipped_parts"] += len(final_parts)
            if source_name:
                st["names"].add(source_name)
            if source_code:
                st["codes"].add(source_code)
            for geographic_part, tm_part in final_parts.values():
                # The source script de-duplicates within each source-feature /
                # mountain pair only. Identical segments from distinct source
                # features remain separate and retain their source attributes.
                length = tm_part.length
                st["clipped_length_m"] += length
                props = dict(attrs)
                props.update({"mountain_id": zone["id"], "mountain_name": zone["name"], "source_mountain_code": source_code,
                    "source_mountain_name": source_name, "source_segment_id": source_id,
                    "clip_part_id": f"CLIP{len(features_out)+1:08d}", "clipped_length_m": round(length, 3),
                    "source_data_date": str(attrs.get("DATA_STDR_", ""))})
                features_out.append({"type": "Feature", "properties": props, "geometry": mapping(geographic_part)})

    summary = []
    for zone in zones:
        st = stats[zone["id"]]
        coord = coords.get(zone["id"], {})
        summary.append({"mountain_id": zone["id"], "mountain_name": zone["name"],
            "matched_route_features": st["matched_route_features"], "matched_source_segments": st["matched_source_segments"],
            "clipped_parts": st["clipped_parts"], "clipped_length_m": round(st["clipped_length_m"], 3),
            "source_mountain_names": " | ".join(sorted(st["names"])), "source_mountain_codes": " | ".join(sorted(st["codes"])),
            "match_status": "spatial_intersection" if st["matched_route_features"] else "zero_spatial_intersection",
            "latitude": coord.get("latitude", ""), "longitude": coord.get("longitude", ""),
            "kma_nx": coord.get("nx", ""), "kma_ny": coord.get("ny", "")})
    geo = {"type": "FeatureCollection", "name": "seoul_mountain_trails_clipped",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}, "features": features_out}
    (args.output_dir / "seoul_mountain_trails_clipped.geojson").write_text(json.dumps(geo, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    with (args.output_dir / "seoul_mountain_trail_summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(summary)
    length_sum = sum(float(r["clipped_length_m"]) for r in summary)
    print(f"원본 선형 피처: {source_total}; 대상 산: {len(zones)}; 클립 피처: {len(features_out)}; 속성 길이 합계: {length_sum:.3f} m")
    print(f"출력: {args.output_dir}")


if __name__ == "__main__":
    main()
