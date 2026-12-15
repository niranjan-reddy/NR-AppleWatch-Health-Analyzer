# 🍎 NR's Apple Health Data Analyzer

A comprehensive Jupyter Notebook that parses, analyzes, and visualizes Apple HealthKit export data with **outlier detection**, **clinical threshold checks**, **trend analysis**, and a **health issues summary**.

---

## Features

- **Full XML Parsing** — Extracts all records and workouts from the Apple Health export ZIP file.
- **45+ Health Metrics** — Heart rate, blood pressure, blood glucose, SpO₂, respiratory rate, body mass, steps, distance, energy, exercise time, VO₂ Max, walking/running metrics, sleep analysis, and more.
- **Outlier Detection** — IQR-based outlier flagging highlighted on every plot.
- **Clinical Thresholds** — Reference lines for tachycardia, hypertension staging, diabetic glucose levels, hypoxemia, WHO exercise minimums, etc.
- **Trend Analysis** — Compares first 90 days vs. last 90 days to detect improving or declining trends.
- **Visualizations** — Daily bar charts with rolling averages, monthly box plots, hourly heatmaps, correlation matrices, year-over-year comparisons, and weekly patterns.
- **Health Issues Summary** — Automatically categorizes detected issues into CRITICAL and WARNING levels with actionable recommendations.
- **Print-Optimized XHTML Export** — An export cell writes two self-contained XHTML files: one with the full executed notebook (code, outputs, images) and a `No_Source` version containing only Markdown, results, graphs and images. Files found in `Health_Reports/` and `Reports/` are included as a report appendix.
- **Results PDF Export** — The final cell converts the `No_Source` XHTML into a PDF with narrow 0.5 in margins and all text 3 pt smaller than on screen (graphs keep their size) (via headless Google Chrome, falling back to Microsoft Edge). Report PDFs are appended as pages, other report files are embedded as PDF attachments, and the cell verifies that every text line, image and report page made it into the PDF.

## Metrics Analyzed

| Category | Metrics |
|---|---|
| **Heart** | Heart Rate (avg/min/max), Resting HR, HRV (SDNN), Walking HR, HR Recovery |
| **Cardiovascular** | Blood Pressure (systolic/diastolic), VO₂ Max, 6-Min Walk Test |
| **Blood** | Blood Glucose, Oxygen Saturation (SpO₂) |
| **Respiratory** | Respiratory Rate |
| **Body** | Body Mass, Body Fat Percentage |
| **Activity** | Steps, Distance (walking/running/cycling), Flights Climbed, Exercise Time, Stand Time |
| **Energy** | Active Energy Burned, Basal Energy Burned |
| **Walking/Running** | Speed, Step Length, Double Support %, Asymmetry %, Steadiness, Running Power, Vertical Oscillation |
| **Mobility** | Stair Ascent/Descent Speed |
| **Environment** | Environmental Audio Exposure, Headphone Audio Exposure, Time in Daylight |
| **Sleep** | Sleep Analysis with stage breakdown (Core, Deep, REM, Awake) |
| **Workouts** | Duration, type distribution, and trends |

---

## Prerequisites

- **Python 3.10+**
- **Apple Health Export** — A ZIP file exported from the Apple Health app on your iPhone.

## Setup

### 1. Clone the Repository

```bash
git clone <repository-url>
cd NR_AppleHealth_Analysis
```

### 2. Create a Virtual Environment

```bash
python -m venv .venv
```

Activate it:

- **Windows (PowerShell):** `.venv\Scripts\Activate.ps1`
- **macOS/Linux:** `source .venv/bin/activate`

### 3. Install Dependencies

```bash
pip install pandas numpy matplotlib seaborn scipy jupyter nbformat nbconvert beautifulsoup4 pypdf
```

### 4. Add Your Health Data

1. On your iPhone, open the **Health** app.
2. Tap your profile picture → **Export All Health Data**.
3. Save the resulting ZIP file into the `data/` directory:

```
data/Apple Health Data Export - 2025-03-19.zip
```

> **Note:** Update the `ZIP_PATH` variable in the notebook if your filename differs.

### 5. Run the Notebook

```bash
jupyter notebook Junie-Analyzer-Enhanced_2026_data-custom_range.ipynb
```

Run the notebook from the repository root so it can find the notebook and report folders. After the analysis cells have executed, run the final **Export the Jupyter Notebook** cell. It writes a file named `Health_Analysis_Executed_Print_Optimized_<timestamp>.xhtml` into the current working directory. Open the XHTML file in a browser to print or save it as a PDF. If the saved `.ipynb` file doesn't yet contain the run's outputs (IDEs such as PyCharm save outputs only after "Run All" finishes), the export cell re-executes the analysis cells headlessly to capture the graphs, which takes a few extra minutes. Finally, run the **Export the Results to PDF** cell to produce `Health_Analysis_Results_No_Source_<timestamp>.pdf` from the latest `No_Source` XHTML export; this requires Google Chrome or Microsoft Edge to be installed.

To execute the notebook headlessly:

```bash
jupyter nbconvert --to notebook --execute Junie-Analyzer-Enhanced_2026_data-custom_range.ipynb --ExecutePreprocessor.timeout=600
```

---

## Project Structure

```
NR_AppleHealth_Analysis/
├── Junie-Analyzer.ipynb                  # Main analysis notebook (37 sections, 77 cells)
├── Junie-Analyzer-original-working.ipynb # Original version (basic analysis, no outlier detection)
├── desktop_app/                          # NR's Windows desktop app and offline installer source
├── README.md                             # This file
├── .gitignore                            # Git ignore rules
├── data/                                 # Health export ZIP files (not tracked)
│   └── Apple Health Data Export - *.zip
└── WIP Code/                             # Scratch/experimental notebooks (not tracked)
    ├── Analyzer.ipynb
    ├── Reports.ipynb
    └── main.py
```

## Privacy Notice

Apple Health data contains **sensitive personal health information**. The `data/` directory is excluded from version control via `.gitignore`. Never commit your health export files to a public repository.

## Windows Desktop Application

The **NR's Apple Health Analyzer GA 2.4.0** desktop application and self-contained Windows offline installer are in [`desktop_app/`](desktop_app/README.md). At launch, select a profile (the last-used profile is preselected). Settings lets you add and edit users, including first and last name, age, city, country, email address, and profile picture. Apple Health ZIP/XML exports are imported locally with an elapsed-time indicator and overlapping records are deduplicated. Health charts and exported PDFs include plain-language summaries. The installer includes the runtime and a multi-version uninstaller. The app-specific EULA is in `desktop_app/EULA.txt`; obtain legal review before distribution because no EULA can guarantee protection against all claims or override non-waivable law.

Profile databases, pictures, imports, and reports are stored under `%LOCALAPPDATA%\AppleHealthAnalyzer`, outside the installation directory, and are retained when uninstalling. See `desktop_app/README.md` for build instructions, supported profile-picture formats, and installer details.

## License

This project is proprietary and licensed for personal, non-commercial use. See [LICENSE.txt](LICENSE.txt); the desktop application is also subject to its [EULA](desktop_app/EULA.txt).
