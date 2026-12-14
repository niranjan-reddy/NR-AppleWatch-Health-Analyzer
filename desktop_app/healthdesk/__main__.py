"""Launch the pywebview desktop application."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys

import webview

from .api import DesktopApi
from .service import HealthService
from .storage import Store


def configure_logging(store: Store) -> None:
    logger = logging.getLogger("healthdesk")
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    (store.root / "logs").mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        store.root / "logs" / "healthdesk.log", maxBytes=2_000_000, backupCount=4, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(console)
    logger.addHandler(file_handler)


def main() -> None:
    store = Store()
    configure_logging(store)
    service = HealthService(store)
    api = DesktopApi(store, service)
    from . import __version__
    ui = Path(__file__).with_name("ui") / "index.html"
    window = webview.create_window(
        f"NR's Apple Health Analyzer {__version__}",
        ui.as_uri(),
        js_api=api,
        width=1320,
        height=900,
        min_size=(960, 680),
        background_color="#f5f8f8",
    )
    api.window = window
    logging.getLogger("healthdesk").info("Application started; data directory: %s", store.root)
    webview.start(debug=False)


if __name__ == "__main__":
    main()
