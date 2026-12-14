"""Version discovery and interactive multi-version uninstall assistant."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
import winreg

log = logging.getLogger("healthdesk.maintenance")

UNINSTALL_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
PRODUCT_PREFIX = "Apple Health Analyzer"
PRODUCT_PUBLISHER = "Apple Health Analyzer"
UNINSTALL_ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL"]


@dataclass(frozen=True)
class InstalledVersion:
    version: str
    install_dir: Path
    uninstaller: Path
    display_name: str


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _uninstaller_path(command: str, install_dir: Path) -> Path | None:
    match = re.match(r'\s*"([^"]+)"', command)
    if match:
        candidate = Path(match.group(1))
    else:
        candidate = install_dir / "unins000.exe"
    if candidate.name.casefold() != "unins000.exe" or not candidate.is_file():
        candidate = install_dir / "unins000.exe"
    return candidate.resolve() if candidate.is_file() else None


def _registry_roots() -> Iterable[tuple[int, int]]:
    yield winreg.HKEY_CURRENT_USER, 0
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        yield winreg.HKEY_LOCAL_MACHINE, view


def find_installed_versions() -> list[InstalledVersion]:
    found: dict[str, InstalledVersion] = {}
    for root, view in _registry_roots():
        try:
            with winreg.OpenKey(root, UNINSTALL_PATH, 0, winreg.KEY_READ | view) as parent:
                children = []
                index = 0
                while True:
                    try:
                        children.append(winreg.EnumKey(parent, index))
                        index += 1
                    except OSError:
                        break
                for child in children:
                    try:
                        with winreg.OpenKey(parent, child, 0, winreg.KEY_READ) as entry:
                            display_name = winreg.QueryValueEx(entry, "DisplayName")[0]
                            publisher = winreg.QueryValueEx(entry, "Publisher")[0]
                            version = winreg.QueryValueEx(entry, "DisplayVersion")[0]
                            location = winreg.QueryValueEx(entry, "InstallLocation")[0]
                            uninstall_string = winreg.QueryValueEx(entry, "UninstallString")[0]
                    except OSError:
                        continue
                    if not str(display_name).startswith(PRODUCT_PREFIX):
                        continue
                    if publisher != PRODUCT_PUBLISHER or not location:
                        continue
                    install_dir = Path(location).expanduser().resolve()
                    uninstaller = _uninstaller_path(str(uninstall_string), install_dir)
                    if not uninstaller:
                        log.warning("Skipped invalid uninstall registration: %s", display_name)
                        continue
                    item = InstalledVersion(str(version), install_dir, uninstaller, str(display_name))
                    found[str(install_dir).casefold()] = item
        except FileNotFoundError:
            continue
    return sorted(found.values(), key=lambda item: version_key(item.version), reverse=True)


def _run_selected(versions: list[InstalledVersion]) -> tuple[bool, str]:
    failures: list[str] = []
    current_dir = Path(sys.executable).resolve().parent
    for item in versions:
        if item.install_dir.resolve() == current_dir:
            continue
        try:
            result = subprocess.run(
                [str(item.uninstaller), *UNINSTALL_ARGS],
                cwd=str(item.install_dir),
                check=False,
                timeout=60 * 60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.exception("Could not uninstall %s", item.display_name)
            failures.append(f"{item.display_name} ({item.install_dir}): {exc}")
            continue
        if result.returncode:
            failures.append(f"{item.display_name} ({item.install_dir}): exit code {result.returncode}")
    return not failures, "\n".join(failures)


def main() -> int:
    import tkinter as tk
    from tkinter import messagebox, ttk

    current_dir = Path(sys.executable).resolve().parent
    versions = find_installed_versions()
    if len(versions) < 2:
        return 0

    root = tk.Tk()
    root.title("Apple Health Analyzer — uninstall versions")
    root.geometry("700x440")
    root.minsize(580, 350)
    root.resizable(True, True)

    frame = ttk.Frame(root, padding=18)
    frame.pack(fill="both", expand=True)
    ttk.Label(
        frame,
        text="Other installed versions",
        font=("Segoe UI", 15, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        frame,
        text="This version will be removed. Select any other versions to remove too, or keep them installed.",
        wraplength=650,
    ).pack(anchor="w", pady=(6, 12))

    tree = ttk.Treeview(frame, columns=("version", "location"), show="headings", selectmode="extended")
    tree.heading("version", text="VERSION")
    tree.heading("location", text="INSTALL LOCATION")
    tree.column("version", width=110, stretch=False)
    tree.column("location", width=490)
    tree.pack(fill="both", expand=True)
    row_by_key: dict[str, InstalledVersion] = {}
    for index, item in enumerate(versions):
        marker = "  (this version)" if item.install_dir.resolve() == current_dir else ""
        key = f"version-{index}"
        row_by_key[key] = item
        tree.insert("", "end", iid=key, values=(item.version + marker, str(item.install_dir)))

    result = {"exit_code": 1}

    def finish(remove: list[InstalledVersion]) -> None:
        ok, errors = _run_selected(remove)
        if not ok:
            messagebox.showerror(
                "Some versions could not be removed",
                "The current version will not be uninstalled. Close other application windows and try again.\n\n" + errors,
                parent=root,
            )
            result["exit_code"] = 1
            return
        result["exit_code"] = 0
        root.destroy()

    def uninstall_all() -> None:
        finish(versions)

    def uninstall_selected() -> None:
        chosen = [row_by_key[key] for key in tree.selection()]
        if not chosen:
            messagebox.showinfo(
                "Select versions",
                "Select one or more versions to remove, or choose Keep other versions.",
                parent=root,
            )
            return
        finish(chosen)

    def keep_other_versions() -> None:
        result["exit_code"] = 0
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(14, 0))
    ttk.Button(buttons, text="Uninstall all versions", command=uninstall_all).pack(side="left")
    ttk.Button(buttons, text="Uninstall selected", command=uninstall_selected).pack(side="left", padx=8)
    ttk.Button(buttons, text="Keep other versions", command=keep_other_versions).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", keep_other_versions)
    root.mainloop()
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
