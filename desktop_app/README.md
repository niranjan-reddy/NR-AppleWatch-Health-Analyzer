# NR's Apple Health Analyzer GA 2.4.0

GA 2.4.0 follows GA 2.3.0. The Windows app is NR's local `pywebview` desktop application. At launch, choose a profile from the list; the last-used profile is preselected. Settings lets you add users and edit their first and last name, age, city, country, email address, and profile picture. Existing profile databases are migrated in place to add these fields. Each profile's details, picture, health data, and reports are kept locally in `%LOCALAPPDATA%\AppleHealthAnalyzer`, outside the installation directory. Apple Health ZIP/XML exports are processed on-device with an elapsed-time indicator; exact overlapping measurements across imports are skipped, even if their source-device labels differ. Reports include plain-language metric summaries and informational trend comparisons. Weather is an optional Open-Meteo lookup; importing, charts, workout route maps, history, and PDF reports work without a network connection.

## Run from source

From this directory, install `requirements.txt` and start the app:

```powershell
python -m pip install -r requirements.txt
python -m healthdesk
```

Windows needs the Microsoft Edge WebView2 Runtime. The desktop app does not open a browser window.

## Build the GA 2.4.0 offline installer

Install Python 3.10+ and Inno Setup 6 on a 64-bit Windows build computer. While online, run `.\prepare_webview2.ps1` to download Microsoft's official Evergreen Standalone x64 runtime installer. Then run `.\build_windows.ps1`. The version-specific Inno Setup `AppId` must be changed to a new GUID for each future GA release so separate releases can be installed side by side.

The setup wizard presents `EULA.txt` for agreement before installation, lets users independently select Start Menu and desktop shortcuts, and installs into a version-specific folder. It scans installed Apple Health Analyzer versions: newer versions trigger a continue-or-abort warning, and older/equal versions can be selected for removal or left installed. This allows side-by-side installation. The installed uninstaller also scans registered versions and offers removal of all, selected, or only the current version. Application data is outside the install folder and is retained when the software is uninstalled.

The resulting `dist\installer\AppleHealthAnalyzer-GA-2.4.0-x64.exe` contains the frozen Python application, its Python libraries, Matplotlib fonts, version-selection helper, and Microsoft's signed WebView2 Evergreen Standalone x64 runtime. Inno Setup embeds the specified EULA in the wizard. Copy the resulting installer to an offline Windows computer.

**Legal review before distribution:** `EULA.txt` contains app-specific terms covering sensitive health/profile data, medical-use limitations, optional weather requests to Open-Meteo, local-storage risks, warranties, and liability. It is a draft, not legal advice or a guarantee of protection. Have a lawyer review it for your legal identity, distribution countries, consumer-protection laws, privacy obligations, and the remedies that can legally be limited before distributing the installer.

The installed app stores all profiles, imports, and reports locally. Profiles are separated by profile ID in every record query and in their own source-file folders. The Settings tab contains a chronological local audit trail; it logs activity metadata, not health measurements. Both console and rotating file logs are enabled; the packaged app opens a console alongside the desktop window so console logs remain available.

The parser streams the potentially large `export.xml` member without extracting it to disk, and imports GPX workout routes into compact offline route maps. Re-importing the same export for a profile is detected as a duplicate.

## Existing notebook files

The desktop application source is self-contained in this `desktop_app` directory; it does not import or require the supplied Jupyter notebooks, scratch scripts, or the repository's `data` folder at runtime. If you are switching entirely to the desktop app, you can archive or remove those older notebook and scratch files after making a backup. Keep `desktop_app`, and do not delete the original export until you have imported it into a profile and verified the import. Imported source exports are copied into that profile's local application-data folder.
