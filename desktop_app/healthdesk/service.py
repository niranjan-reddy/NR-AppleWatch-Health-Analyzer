"""Health-data import, querying, trend calculation, and offline report generation."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import uuid
from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from .parser import apple_export_stream, iter_routes, parse_health_xml, safe_filename
from .storage import Store

log = logging.getLogger("healthdesk")

METRIC_LABELS = {
    "HKQuantityTypeIdentifierStepCount": "Steps",
    "HKQuantityTypeIdentifierHeartRate": "Heart rate",
    "HKQuantityTypeIdentifierRestingHeartRate": "Resting heart rate",
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": "Heart rate variability",
    "HKQuantityTypeIdentifierActiveEnergyBurned": "Active energy",
    "HKQuantityTypeIdentifierBasalEnergyBurned": "Basal energy",
    "HKQuantityTypeIdentifierDistanceWalkingRunning": "Walking/running distance",
    "HKQuantityTypeIdentifierDistanceCycling": "Cycling distance",
    "HKQuantityTypeIdentifierFlightsClimbed": "Flights climbed",
    "HKQuantityTypeIdentifierAppleExerciseTime": "Exercise time",
    "HKQuantityTypeIdentifierAppleStandTime": "Stand time",
    "HKQuantityTypeIdentifierOxygenSaturation": "Blood oxygen",
    "HKQuantityTypeIdentifierBloodPressureSystolic": "Systolic blood pressure",
    "HKQuantityTypeIdentifierBloodPressureDiastolic": "Diastolic blood pressure",
    "HKQuantityTypeIdentifierBloodGlucose": "Blood glucose",
    "HKQuantityTypeIdentifierBodyMass": "Body mass",
    "HKQuantityTypeIdentifierBodyFatPercentage": "Body fat percentage",
    "HKQuantityTypeIdentifierVO2Max": "VO₂ max",
    "HKQuantityTypeIdentifierRespiratoryRate": "Respiratory rate",
    "HKQuantityTypeIdentifierWalkingSpeed": "Walking speed",
    "HKQuantityTypeIdentifierWalkingStepLength": "Walking step length",
    "HKQuantityTypeIdentifierWalkingAsymmetryPercentage": "Walking asymmetry",
    "HKQuantityTypeIdentifierWalkingDoubleSupportPercentage": "Double support",
    "HKQuantityTypeIdentifierEnvironmentalAudioExposure": "Environmental audio",
    "HKQuantityTypeIdentifierHeadphoneAudioExposure": "Headphone audio",
    "HKQuantityTypeIdentifierTimeInDaylight": "Time in daylight",
    "HKQuantityTypeIdentifierBodyTemperature": "Body temperature",
    "HKQuantityTypeIdentifierBasalBodyTemperature": "Basal body temperature",
    "HKQuantityTypeIdentifierAppleSleepingWristTemperature": "Wrist temperature during sleep",
    "HKQuantityTypeIdentifierElectrodermalActivity": "Electrodermal activity",
}

AVERAGE_TYPES = (
    "HeartRate", "BloodPressure", "BloodGlucose", "OxygenSaturation", "BodyMass",
    "BodyFatPercentage", "VO2Max", "RespiratoryRate", "WalkingSpeed",
    "WalkingStepLength", "WalkingAsymmetryPercentage", "WalkingDoubleSupportPercentage",
    "HeartRateVariabilitySDNN", "EnvironmentalAudioExposure", "HeadphoneAudioExposure",
    "BodyTemperature", "BasalBodyTemperature", "AppleSleepingWristTemperature",
    "ElectrodermalActivity",
)


def metric_label(record_type: str) -> str:
    record_type, separator, category_value = record_type.partition("::")
    if separator:
        stage_names = {
            "HKCategoryValueSleepAnalysisAsleepCore": "Core sleep",
            "HKCategoryValueSleepAnalysisAsleepDeep": "Deep sleep",
            "HKCategoryValueSleepAnalysisAsleepREM": "REM sleep",
            "HKCategoryValueSleepAnalysisAwake": "Awake",
            "HKCategoryValueSleepAnalysisAsleepUnspecified": "Asleep",
            "HKCategoryValueSleepAnalysisInBed": "In bed",
        }
        return stage_names.get(category_value, category_value.replace("HKCategoryValueSleepAnalysis", "Sleep "))
    if record_type in METRIC_LABELS:
        return METRIC_LABELS[record_type]
    for prefix in ("HKQuantityTypeIdentifier", "HKCategoryTypeIdentifier", "HKWorkoutActivityType"):
        if record_type.startswith(prefix):
            return record_type[len(prefix):].replace("_", " ")
    return record_type


def _record_hash(record: dict[str, object]) -> str:
    payload = "\x1f".join(str(record[key]) for key in (
        "record_type", "value", "unit", "start_date", "end_date", "source_name"
    ))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _file_copy_and_hash(source: Path, destination: Path) -> str:
    digest = hashlib.sha256()
    with source.open("rb") as src, destination.open("wb") as dst:
        while chunk := src.read(1024 * 1024):
            digest.update(chunk)
            dst.write(chunk)
    return digest.hexdigest()


def _daily_value(record_type: str) -> str:
    return "AVG(numeric_value)" if any(part in record_type for part in AVERAGE_TYPES) else "SUM(numeric_value)"


class HealthService:
    def __init__(self, store: Store):
        self.store = store

    def import_file(self, profile_id: str, selected_path: str | Path) -> dict:
        profile = self.store.get_profile(profile_id)
        if not profile:
            raise ValueError("Select a profile before importing data.")
        source = Path(selected_path).expanduser().resolve()
        if not source.is_file():
            raise ValueError("The selected file could not be found.")
        if source.suffix.lower() not in (".zip", ".xml"):
            raise ValueError("Choose an Apple Health ZIP or XML export.")

        import_id = str(uuid.uuid4())
        filename = safe_filename(source.name)
        directory = self.store.root / "profiles" / profile_id / "imports"
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / f"{import_id}_{filename}"
        file_hash = _file_copy_and_hash(source, destination)
        uploaded_at = self.store.now()
        with self.store.connect() as db:
            db.execute(
                """INSERT INTO imports(id,profile_id,filename,stored_path,file_hash,uploaded_at,status)
                   VALUES(?,?,?,?,?,?,?)""",
                (import_id, profile_id, source.name[:255], str(destination), file_hash, uploaded_at, "processing"),
            )
        self.store.audit(profile_id, "health_export_upload_started", {"filename": source.name[:120]})

        try:
            with self.store.connect() as db:
                previous = db.execute(
                    "SELECT id FROM imports WHERE profile_id=? AND file_hash=? AND id<>? AND status='completed' LIMIT 1",
                    (profile_id, file_hash, import_id),
                ).fetchone()
            if previous:
                with self.store.connect() as db:
                    db.execute(
                        "UPDATE imports SET status='duplicate' WHERE id=?",
                        (import_id,),
                    )
                self.store.audit(profile_id, "health_export_duplicate", {"import_id": import_id})
                return {"import_id": import_id, "status": "duplicate", "records": 0, "routes": 0}

            stream, archive = apple_export_stream(source)
            total = 0
            inserted = 0
            minimum: str | None = None
            maximum: str | None = None
            batch: list[tuple] = []
            try:
                with stream:
                    with self.store.connect() as db:
                        db.execute("BEGIN")

                        def save_batch() -> None:
                            nonlocal inserted
                            if not batch:
                                return
                            before = db.total_changes
                            db.executemany(
                                """INSERT OR IGNORE INTO records
                                   (profile_id,import_id,record_hash,record_type,value,numeric_value,
                                    unit,start_date,end_date,source_name)
                                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                                batch,
                            )
                            inserted += db.total_changes - before
                            batch.clear()

                        for item in parse_health_xml(stream):
                            total += 1
                            start = str(item["start_date"])
                            minimum = min(minimum, start) if minimum else start
                            maximum = max(maximum, start) if maximum else start
                            batch.append((
                                profile_id, import_id, _record_hash(item), item["record_type"], item["value"],
                                item["numeric_value"], item["unit"], start, item["end_date"], item["source_name"],
                            ))
                            if len(batch) >= 1000:
                                save_batch()
                        save_batch()
                        routes_added = 0
                        if archive:
                            for route in iter_routes(archive):
                                route_hash = hashlib.sha256(route["points"].encode("utf-8")).hexdigest()
                                before = db.total_changes
                                db.execute(
                                    """INSERT OR IGNORE INTO routes
                                       (profile_id,import_id,route_hash,name,started_at,points_json)
                                       VALUES(?,?,?,?,?,?)""",
                                    (profile_id, import_id, route_hash, route["name"], route["started_at"], route["points"]),
                                )
                                routes_added += db.total_changes - before
                        db.execute(
                            """UPDATE imports SET status='completed',record_count=?,duplicate_count=?,
                               route_count=?,period_start=?,period_end=? WHERE id=?""",
                            (inserted, total - inserted, routes_added, minimum, maximum, import_id),
                        )
                self.store.audit(profile_id, "health_export_imported", {
                    "import_id": import_id, "records": inserted, "duplicates": total - inserted, "routes": routes_added
                })
                log.info("Health import completed for profile %s: %d records, %d routes", profile_id, inserted, routes_added)
                return {
                    "import_id": import_id, "status": "completed", "records": inserted,
                    "duplicates": total - inserted, "routes": routes_added,
                    "period_start": minimum, "period_end": maximum,
                }
            finally:
                if archive:
                    archive.close()
        except Exception as exc:
            with self.store.connect() as db:
                db.execute(
                    "UPDATE imports SET status='failed',error_message=? WHERE id=?",
                    (str(exc)[:500], import_id),
                )
            self.store.audit(profile_id, "health_export_import_failed", {"import_id": import_id})
            log.exception("Health import failed for profile %s", profile_id)
            raise

    def metric_data(
        self, profile_id: str, start: str, end: str, record_types: list[str]
    ) -> list[dict]:
        if not record_types:
            return []
        date.fromisoformat(start)
        date.fromisoformat(end)
        if start > end:
            raise ValueError("The start date must be on or before the end date.")
        allowed = {item["record_type"] for item in self.store.metric_types(profile_id)}
        selected = [item for item in dict.fromkeys(record_types) if item in allowed][:50]
        result = []
        with self.store.connect() as db:
            for metric_key in selected:
                record_type, separator, category_value = metric_key.partition("::")
                expression = _daily_value(record_type)
                category_filter = " AND value=?" if separator else ""
                params = (profile_id, record_type, start, end, category_value) if separator else (
                    profile_id, record_type, start, end
                )
                rows = db.execute(
                    f"""SELECT substr(start_date,1,10) AS day, {expression} AS value,
                               COUNT(*) AS count, MIN(unit) AS unit
                        FROM records WHERE profile_id=? AND record_type=?
                          AND substr(start_date,1,10) BETWEEN ? AND ?
                          {category_filter}
                          AND numeric_value IS NOT NULL
                        GROUP BY day ORDER BY day""",
                    params,
                ).fetchall()
                if rows:
                    result.append({
                        "type": metric_key,
                        "label": metric_label(metric_key),
                        "unit": rows[0]["unit"],
                        "aggregation": "average" if expression.startswith("AVG") else "total",
                        "count": sum(int(row["count"]) for row in rows),
                        "series": [{"date": row["day"], "value": row["value"]} for row in rows],
                    })
                else:
                    categories = db.execute(
                        """SELECT substr(start_date,1,10) AS day,COUNT(*) AS value,MIN(unit) AS unit
                           FROM records WHERE profile_id=? AND record_type=?
                             AND substr(start_date,1,10) BETWEEN ? AND ?"""
                        + category_filter +
                        """ GROUP BY day ORDER BY day""",
                        params,
                    ).fetchall()
                    if categories:
                        result.append({
                            "type": metric_key, "label": metric_label(metric_key),
                            "unit": categories[0]["unit"] or "records", "aggregation": "count",
                            "count": sum(int(row["value"]) for row in categories),
                            "series": [{"date": row["day"], "value": row["value"]} for row in categories],
                        })
        return result

    def dashboard(self, profile_id: str) -> dict:
        if not self.store.get_profile(profile_id):
            raise ValueError("Select a profile.")
        imports = self.store.import_history(profile_id)
        types = self.store.metric_types(profile_id)
        today = date.today()
        start = (today - timedelta(days=89)).isoformat()
        end = today.isoformat()
        priorities = [
            "HKQuantityTypeIdentifierStepCount",
            "HKQuantityTypeIdentifierActiveEnergyBurned",
            "HKQuantityTypeIdentifierHeartRate",
            "HKQuantityTypeIdentifierAppleExerciseTime",
            "HKQuantityTypeIdentifierRestingHeartRate",
            "HKQuantityTypeIdentifierOxygenSaturation",
        ]
        available = {item["record_type"] for item in types}
        selected = [item for item in priorities if item in available][:4]
        with self.store.connect() as db:
            route_rows = db.execute(
                """SELECT name,started_at,points_json FROM routes
                   WHERE profile_id=? ORDER BY started_at DESC LIMIT 6""",
                (profile_id,),
            ).fetchall()
            totals = db.execute(
                "SELECT COUNT(*) AS records, MIN(start_date) AS first, MAX(start_date) AS latest FROM records WHERE profile_id=?",
                (profile_id,),
            ).fetchone()
        return {
            "imports": imports,
            "types": types,
            "charts": self.metric_data(profile_id, start, end, selected),
            "routes": [
                {"name": row["name"], "started_at": row["started_at"], "points": json.loads(row["points_json"])}
                for row in route_rows
            ],
            "totals": dict(totals),
        }

    def export_pdf(
        self, profile_id: str, destination: str | Path, start: str, end: str, record_types: list[str]
    ) -> Path:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import inch
        from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        profile = self.store.get_profile(profile_id)
        if not profile:
            raise ValueError("Select a profile.")
        metrics = self.metric_data(profile_id, start, end, record_types)
        if not metrics:
            raise ValueError("No health records were found for the selected metrics and dates.")
        target = Path(destination).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        styles = getSampleStyleSheet()
        story = [
            Paragraph("Apple Health Report", styles["Title"]),
            Paragraph(f"Profile: {escape(profile['name'])} &nbsp;&nbsp; Period: {start} to {end}", styles["Normal"]),
            Spacer(1, 0.18 * inch),
        ]
        summary = [["Metric", "Records", "Latest value", "Unit"]]
        for metric in metrics:
            latest = metric["series"][-1]["value"]
            summary.append([metric["label"], str(metric["count"]), f"{latest:,.2f}", metric["unit"]])
        table = Table(summary, repeatRows=1, colWidths=[2.5 * inch, 0.8 * inch, 1.2 * inch, 1.2 * inch])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#153f50")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef5f5")]),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cad8dc")),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.extend([table, Spacer(1, 0.2 * inch)])
        palette = ["#18a999", "#ee964b", "#477998", "#9b5de5", "#e05d5d", "#618b4a"]
        for index, metric in enumerate(metrics):
            figure = Figure(figsize=(7.1, 3.2), dpi=120, facecolor="white")
            axis = figure.subplots()
            axis.plot(
                [item["date"] for item in metric["series"]],
                [item["value"] for item in metric["series"]],
                color=palette[index % len(palette)], linewidth=2, marker="o", markersize=2.5,
            )
            axis.set_title(metric["label"], loc="left", fontsize=12, fontweight="bold")
            axis.set_ylabel(metric["unit"] or metric["aggregation"])
            axis.grid(axis="y", alpha=0.25)
            axis.tick_params(axis="x", labelrotation=25, labelsize=7)
            figure.tight_layout()
            image_buffer = io.BytesIO()
            FigureCanvasAgg(figure).print_png(image_buffer)
            image_buffer.seek(0)
            story.append(Image(image_buffer, width=6.9 * inch, height=3.1 * inch))
            story.append(Spacer(1, 0.08 * inch))
        SimpleDocTemplate(str(target), pagesize=letter, rightMargin=0.55 * inch, leftMargin=0.55 * inch).build(story)
        self.store.audit(profile_id, "pdf_report_exported", {
            "filename": target.name, "start": start, "end": end, "metric_count": len(metrics)
        })
        log.info("PDF report exported for profile %s: %s", profile_id, target.name)
        return target
