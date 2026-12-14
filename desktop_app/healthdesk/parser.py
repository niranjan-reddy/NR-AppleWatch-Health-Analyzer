"""Streaming readers for Apple Health XML and GPX export data."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, Iterator


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d %H:%M:%S %z")
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return (parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed).isoformat()
        except ValueError:
            return None


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_health_xml(stream: BinaryIO) -> Iterator[dict[str, object]]:
    """Yield Apple Health records and workouts without loading the XML into memory."""
    for _, element in ET.iterparse(stream, events=("end",)):
        kind = _local_name(element.tag)
        if kind == "Record":
            attrs = element.attrib
            record_type = attrs.get("type")
            start = _date(attrs.get("startDate"))
            if record_type and start:
                end = _date(attrs.get("endDate")) or start
                numeric_value = _number(attrs.get("value"))
                unit = attrs.get("unit", "")
                if record_type == "HKCategoryTypeIdentifierSleepAnalysis":
                    duration = datetime.fromisoformat(end) - datetime.fromisoformat(start)
                    numeric_value = max(duration.total_seconds(), 0) / 60
                    unit = "min"
                yield {
                    "record_type": record_type,
                    "value": attrs.get("value", ""),
                    "numeric_value": numeric_value,
                    "unit": unit,
                    "start_date": start,
                    "end_date": end,
                    "source_name": attrs.get("sourceName", ""),
                }
            element.clear()
        elif kind == "Workout":
            attrs = element.attrib
            start = _date(attrs.get("startDate"))
            if start:
                duration = _number(attrs.get("duration"))
                yield {
                    "record_type": attrs.get("workoutActivityType", "Workout"),
                    "value": str(duration if duration is not None else ""),
                    "numeric_value": duration,
                    "unit": attrs.get("durationUnit", "min"),
                    "start_date": start,
                    "end_date": _date(attrs.get("endDate")) or start,
                    "source_name": attrs.get("sourceName", ""),
                }
            element.clear()
        else:
            element.clear()


def _route_points(stream: BinaryIO, max_points: int = 800) -> tuple[str | None, list[list[float]]]:
    """Read GPX coordinates and downsample long tracks for compact offline maps."""
    points: list[list[float]] = []
    started_at: str | None = None
    in_trackpoint = False
    trackpoint: list[float] | None = None
    for event, element in ET.iterparse(stream, events=("start", "end")):
        kind = _local_name(element.tag)
        if event == "start" and kind == "trkpt":
            try:
                trackpoint = [float(element.attrib["lat"]), float(element.attrib["lon"])]
            except (KeyError, ValueError):
                trackpoint = None
            in_trackpoint = True
        elif event == "end" and in_trackpoint and kind == "time" and started_at is None:
            started_at = _date(element.text)
            element.clear()
        elif event == "end" and kind == "trkpt":
            if trackpoint is not None:
                points.append(trackpoint)
            in_trackpoint = False
            trackpoint = None
            element.clear()
        elif event == "end":
            element.clear()
        else:
            element.clear()
    if len(points) > max_points:
        step = (len(points) - 1) / (max_points - 1)
        points = [points[round(i * step)] for i in range(max_points)]
    return started_at, points


def iter_routes(archive: zipfile.ZipFile) -> Iterator[dict[str, object]]:
    for item in archive.infolist():
        if item.is_dir() or not item.filename.lower().endswith(".gpx"):
            continue
        if item.file_size > 32 * 1024 * 1024:
            continue
        with archive.open(item) as stream:
            started_at, points = _route_points(stream)
        if len(points) >= 2:
            name = Path(item.filename).name
            yield {"name": name, "started_at": started_at, "points": json.dumps(points)}


def apple_export_stream(path: Path) -> tuple[BinaryIO, zipfile.ZipFile | None]:
    """Open an XML export or the export.xml member of an Apple Health ZIP."""
    suffix = path.suffix.lower()
    if suffix == ".xml":
        return path.open("rb"), None
    if suffix != ".zip":
        raise ValueError("Choose an Apple Health ZIP export or XML export.")
    archive = zipfile.ZipFile(path)
    candidates = [
        item for item in archive.infolist()
        if not item.is_dir() and Path(item.filename).name.lower() == "export.xml"
    ]
    if not candidates:
        archive.close()
        raise ValueError("This ZIP does not contain an Apple Health export.xml file.")
    member = min(candidates, key=lambda item: (item.filename.count("/"), item.filename))
    if member.file_size == 0:
        archive.close()
        raise ValueError("The export.xml file in this ZIP is empty.")
    return archive.open(member), archive


def safe_filename(name: str) -> str:
    stem = Path(name).stem
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")
    return (safe[:80] or "health-export") + Path(name).suffix.lower()
