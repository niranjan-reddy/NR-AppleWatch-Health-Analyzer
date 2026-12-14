"""pywebview bridge for the local desktop interface."""

from __future__ import annotations

import base64
import json
import logging
import os
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import webview

from .service import HealthService
from .storage import Store

log = logging.getLogger("healthdesk")


class DesktopApi:
    def __init__(self, store: Store, service: HealthService):
        self.store = store
        self.service = service
        self.window = None

    def _profile_id(self) -> str:
        profile_id = self.store.active_profile_id()
        if not profile_id or not self.store.get_profile(profile_id):
            raise ValueError("Create or select a profile first.")
        return profile_id

    def get_state(self) -> dict:
        profiles = self.store.profiles()
        active_id = self.store.active_profile_id()
        if active_id and not any(item["id"] == active_id for item in profiles):
            active_id = None
        return {
            "profiles": profiles,
            "active_profile_id": active_id,
            "version": "1.0.0",
        }

    @staticmethod
    def _profile_details(details: dict | None, fallback_name: str = "") -> dict:
        details = details or {}
        return {
            "first_name": details.get("first_name") or fallback_name,
            "last_name": details.get("last_name", ""),
            "age": details.get("age"),
            "city": details.get("city", ""),
            "country": details.get("country", ""),
            "email": details.get("email", ""),
        }

    @staticmethod
    def _picture_data(path: Path) -> str:
        image_types = {
            ".png": ("image/png", lambda header: header.startswith(b"\x89PNG\r\n\x1a\n")),
            ".jpg": ("image/jpeg", lambda header: header.startswith(b"\xff\xd8\xff")),
            ".jpeg": ("image/jpeg", lambda header: header.startswith(b"\xff\xd8\xff")),
            ".webp": ("image/webp", lambda header: header[:4] == b"RIFF" and header[8:12] == b"WEBP"),
        }
        image_type = image_types.get(path.suffix.lower())
        if not image_type or not path.is_file():
            raise ValueError("Choose a PNG, JPEG, or WebP profile picture.")
        if path.stat().st_size > 5 * 1024 * 1024:
            raise ValueError("Profile pictures must be 5 MB or smaller.")
        data = path.read_bytes()
        if not image_type[1](data[:12]):
            raise ValueError("The selected file is not a valid PNG, JPEG, or WebP image.")
        encoded = base64.b64encode(data).decode("ascii")
        return f"data:{image_type[0]};base64,{encoded}"

    @staticmethod
    def _public_profile(profile: dict) -> dict:
        return {key: value for key, value in profile.items() if key != "picture_path"}

    def create_profile(self, name: str, city: str = "", details: dict | None = None) -> dict:
        fields = self._profile_details(details, name)
        fields["city"] = city or fields["city"]
        profile_city = fields.pop("city")
        profile = self.store.create_profile(name, profile_city, **fields)
        picture_path = (details or {}).get("picture_path")
        if picture_path:
            profile = self.store.update_profile(
                profile["id"], **fields, picture_source=picture_path
            )
        self.store.set_active_profile(profile["id"])
        log.info("Created a local health profile")
        return self._public_profile(profile)

    def select_profile(self, profile_id: str) -> dict:
        self.store.set_active_profile(profile_id)
        profile = self.store.get_profile(profile_id)
        log.info("Selected a local health profile")
        return self._public_profile(profile)

    def update_profile(self, profile_id: str, details: dict) -> dict:
        fields = self._profile_details(details)
        profile = self.store.update_profile(
            profile_id,
            **fields,
            picture_source=details.get("picture_path") or None,
        )
        log.info("Updated profile details")
        return self._public_profile(profile)

    def select_profile_picture(self) -> dict | None:
        selected = self.window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("Profile pictures (*.png;*.jpg;*.jpeg;*.webp)",),
        )
        if not selected:
            return None
        path = Path(selected[0] if isinstance(selected, (tuple, list)) else selected).expanduser().resolve()
        return {"path": str(path), "data_url": self._picture_data(path)}

    def get_profile_picture(self, profile_id: str) -> str | None:
        profile = self.store.get_profile(profile_id)
        if not profile:
            raise ValueError("Profile not found.")
        path = profile["picture_path"]
        return self._picture_data(Path(path)) if path else None

    def update_city(self, city: str) -> dict:
        profile_id = self._profile_id()
        self.store.update_city(profile_id, city)
        return {"city": " ".join(city.split())[:100]}

    def get_dashboard(self) -> dict:
        profile_id = self._profile_id()
        return self.service.dashboard(profile_id)

    def get_metrics(self) -> list[dict]:
        return self.store.metric_types(self._profile_id())

    def get_history(self) -> list[dict]:
        return self.store.import_history(self._profile_id())

    def select_and_import(self) -> dict | None:
        profile_id = self._profile_id()
        selected = self.window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("Apple Health exports (*.zip;*.xml)", "All files (*.*)"),
        )
        if not selected:
            return None
        path = selected[0] if isinstance(selected, (tuple, list)) else selected
        return self.service.import_file(profile_id, path)

    def get_custom_data(self, start: str, end: str, record_types: list[str]) -> list[dict]:
        profile_id = self._profile_id()
        self.store.audit(profile_id, "custom_view_run", {
            "start": start, "end": end, "metric_count": len(record_types)
        })
        return self.service.metric_data(profile_id, start, end, record_types)

    def export_pdf(self, start: str, end: str, record_types: list[str]) -> str | None:
        profile_id = self._profile_id()
        date.fromisoformat(start)
        date.fromisoformat(end)
        report_directory = self.store.root / "profiles" / profile_id / "reports"
        report_directory.mkdir(parents=True, exist_ok=True)
        selected = self.window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(report_directory),
            save_filename=f"Health_Report_{date.today().isoformat()}.pdf",
            file_types=("PDF files (*.pdf)",),
        )
        if not selected:
            return None
        target = selected[0] if isinstance(selected, (tuple, list)) else selected
        if Path(target).suffix.lower() != ".pdf":
            target = str(target) + ".pdf"
        result = self.service.export_pdf(profile_id, target, start, end, record_types)
        return str(result)

    def get_audit(self) -> list[dict]:
        return self.store.audit_history(None)

    def record_interaction(self, action: str) -> None:
        allowed = {"home_opened", "history_opened", "analyze_opened", "custom_view_opened", "reports_opened", "settings_opened"}
        if action in allowed:
            self.store.audit(self._profile_id(), action)

    def get_weather(self) -> dict:
        profile = self.store.get_profile(self._profile_id())
        city = profile["city"].strip()
        if not city:
            return {"available": False, "message": "Add a city in Settings to see local weather."}
        try:
            query = urllib.parse.urlencode({"name": city, "count": 1, "language": "en", "format": "json"})
            place = self._get_json(f"https://geocoding-api.open-meteo.com/v1/search?{query}")
            results = place.get("results") or []
            if not results:
                return {"available": False, "message": f"No weather location found for {city}."}
            location = results[0]
            query = urllib.parse.urlencode({
                "latitude": location["latitude"], "longitude": location["longitude"],
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code",
                "temperature_unit": "celsius",
                "timezone": "auto",
            })
            weather = self._get_json(f"https://api.open-meteo.com/v1/forecast?{query}")
            current = weather["current"]
            return {
                "available": True,
                "location": ", ".join(filter(None, (location.get("name"), location.get("admin1")))),
                "temperature": current.get("temperature_2m"),
                "humidity": current.get("relative_humidity_2m"),
                "condition": self._weather_label(current.get("weather_code")),
            }
        except (OSError, ValueError, KeyError, TimeoutError) as exc:
            log.warning("Weather lookup unavailable: %s", exc)
            return {"available": False, "message": "Weather is unavailable while offline."}

    @staticmethod
    def _get_json(url: str) -> dict:
        request = urllib.request.Request(url, headers={"User-Agent": "AppleHealthAnalyzer/1.0"})
        with urllib.request.urlopen(request, timeout=4) as response:
            return json.loads(response.read(256 * 1024).decode("utf-8"))

    @staticmethod
    def _weather_label(code: int | None) -> str:
        labels = {
            0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
            45: "Fog", 48: "Rime fog", 51: "Light drizzle", 53: "Drizzle",
            55: "Heavy drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain",
            71: "Light snow", 73: "Snow", 75: "Heavy snow", 80: "Rain showers",
            81: "Rain showers", 82: "Heavy rain showers", 95: "Thunderstorm",
            96: "Thunderstorm with hail", 99: "Thunderstorm with hail",
        }
        return labels.get(code, "Current conditions")
