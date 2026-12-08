# HTML Report

[![Release](https://img.shields.io/github/v/release/Akaizoku/alteryx-html-report?display_name=tag&color=006FE5)](https://github.com/Akaizoku/alteryx-html-report/releases)
[![Alteryx Designer 2024.1+](https://img.shields.io/badge/Alteryx%20Designer-2024.1%2B-brightgreen.svg)](https://www.alteryx.com/products/alteryx-designer)
[![Alteryx Python SDK 2.6.1](https://img.shields.io/badge/Alteryx%20Python%20SDK-2.6.1-FFC500.svg)](https://pypi.org/project/ayx-python-sdk/)
[![License: MIT](https://img.shields.io/badge/License-MIT-1E1E1E.svg)](LICENSE)

**HTML Report** is an Alteryx Platform SDK (Python SDK v2 + React UI SDK) custom tool for Alteryx Designer. It serialises any incoming data stream into safe, type-aware JSON and generates self-contained, offline interactive HTML5 reports using either a built-in interactive report layout or your own custom HTML template.

## Table of Contents <!-- omit in toc -->

1. [Features](#features)
2. [Installation](#installation)
3. [Configuration](#configuration)
4. [Usage](#usage)
   1. [Built-in Interactive Report Mode](#built-in-interactive-report-mode)
   2. [Custom HTML Template Mode](#custom-html-template-mode)
   3. [Splitting Reports by Group](#splitting-reports-by-group)
5. [Output](#output)
6. [Example Workflow](#example-workflow)
7. [Development and Building](#development-and-building)
   1. [Run Unit Tests](#run-unit-tests)
   2. [Start the React UI Dev Harness](#start-the-react-ui-dev-harness)
   3. [Build and Verify the `.yxi` Package](#build-and-verify-the-yxi-package)
8. [Requirements](#requirements)
9. [License](#license)

## Features

- **Built-in interactive HTML5 report**: Generate a 100% offline, Alteryx-branded executive report with zero template setup, including auto-computed KPI cards, real-time search, column sorting, pagination, CSV export, and a print/PDF-ready layout.
- **Custom HTML template support**: Inject serialised JSON data and report metadata directly into any local `.html` or `.htm` template of any size (UTF-8 / UTF-8-BOM), with automatic creation of missing output directories.
- **Type-aware, script-safe JSON serialisation**: Preserves integers, floats (converting `NaN` and `Inf` safely to `null`), booleans, `null` values, decimals, ISO-8601 dates/timestamps, binary data (base64), and string identifiers (such as `"00123"`). Escapes `</` as `<\/` and JavaScript line separators (`\u2028`, `\u2029`) so data containing `</script>` cannot break the generated HTML document.
- **Multi-report group splitting**: Split an incoming data stream by any column to write one HTML report per unique group value, using `{group}` in the output path or automatic `_<group>` filename suffixing.
- **Metadata template tokens**: Populate `{{REPORT_TITLE}}`, `{{GENERATED_AT}}`, `{{ROW_COUNT}}`, `{{COLUMN_COUNT}}`, and `{{GROUP_VALUE}}` in custom templates, with automatic warnings if the configured JSON placeholder token is missing.
- **Clickable Designer Results links**: Logs every generated HTML report as a clickable hyperlink in the Alteryx Designer Results window, matching native Output Data and Render behaviour.
- **Graceful empty-stream handling**: Generates a valid empty-dataset report (`[]`) when zero records arrive or when run without an input connection.

## Installation

1. Download the latest `HTMLReport_v<version>.yxi` package from the [Releases](https://github.com/Akaizoku/alteryx-html-report/releases) page.
2. Double-click the `.yxi` file to open it with **Alteryx Designer Desktop** (2024.1+ with AMP Engine enabled) and follow the installer prompts.
3. Once installed, **HTML Report** appears in the **Laboratory** tool category.

![HTML Report Installation](Resources/Installation.png)

## Configuration

| Option | Section | Default | Description |
| --- | --- | --- | --- |
| **Report mode** | Main | `Built-in interactive report` | Choose between the built-in offline report or a custom `.html` / `.htm` template. |
| **HTML template file** | Main *(Custom template mode)* | *(empty)* | Local `.html` or `.htm` shell file. Relative paths resolve against the workflow directory. |
| **Output HTML report file** | Main | *(required)* | Local `.html` or `.htm` destination path. Missing parent directories are created automatically. |
| **Report title** | Main | `HTML Report` | Title displayed in the built-in report header and substituted for `{{REPORT_TITLE}}` in custom templates. |
| **Split report by group (optional)** | Main *(when connected)* | `None (single report)` | Incoming column used to generate one report per unique value. Null or blank values are grouped as `Ungrouped`. |
| **JSON placeholder token** | Advanced *(Custom template mode)* | `{{JSON_DATA}}` | Exact token in the template replaced with the serialised JSON array. |
| **Pretty-print injected JSON** | Advanced | `False` | Format injected JSON with 2-space indentation for debugging instead of compact JSON. |

![HTML Report Configuration](Resources/Configuration.png)

## Usage

### Built-in Interactive Report Mode

1. Connect any data stream to the **Input** anchor.
2. Set **Report mode** to **Built-in interactive report**.
3. Set **Output HTML report file** (for example, `output\Executive_Report.html`) and **Report title**.
4. Run the workflow and click the generated file link in the Designer **Results** window to open the report in your browser.

### Custom HTML Template Mode

1. Connect any data stream to the **Input** anchor.
2. Set **Report mode** to **Custom HTML template** and browse to your `.html` or `.htm` template file.
3. Set **Output HTML report file** (relative paths resolve against the workflow directory).
4. Keep the default `{{JSON_DATA}}` placeholder or customise **JSON placeholder token** under **Advanced options**.

A minimal custom template looks like this:

```html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{{REPORT_TITLE}}</title>
</head>
<body>
  <h1>{{REPORT_TITLE}}</h1>
  <p>{{ROW_COUNT}} rows &middot; {{COLUMN_COUNT}} columns &middot; Generated {{GENERATED_AT}}</p>
  <pre id="output"></pre>
  <script>
    const REPORT_DATA = {{JSON_DATA}};
    document.getElementById("output").textContent = JSON.stringify(REPORT_DATA, null, 2);
  </script>
</body>
</html>
```

Supported template tokens:

| Token | Value |
| --- | --- |
| `{{JSON_DATA}}` | Serialised, script-safe JSON array of incoming records (or your custom **JSON placeholder token**). |
| `{{REPORT_TITLE}}` | HTML-escaped value of **Report title**. |
| `{{GENERATED_AT}}` | UTC generation timestamp (`YYYY-MM-DD HH:MM:SS UTC`). |
| `{{ROW_COUNT}}` | Number of records written to the report. |
| `{{COLUMN_COUNT}}` | Number of columns in the incoming stream. |
| `{{GROUP_VALUE}}` | HTML-escaped group value when splitting by group (empty for single reports). |

See [Samples/data/HTMLReport/custom_report_shell.html](Samples/data/HTMLReport/custom_report_shell.html) for a complete styled example.

### Splitting Reports by Group

Select any incoming column in **Split report by group (optional)** to generate one HTML report per unique value in that column:

- Include `{group}` in **Output HTML report file** (for example, `output\Report_{group}.html`) to control where the sanitised group name appears.
- Omit `{group}` to automatically append `_<group>` before `.html` (for example, `output\Report_EMEA.html`).
- Invalid filename characters are sanitised to `_`, and null or blank group values are written under `Ungrouped`.

## Output

Each workflow run writes one or more self-contained, offline `.html` files to the configured output path (creating any missing parent directories automatically) and logs every generated report as a clickable link in the Alteryx Designer **Results** window so you can open it directly in your browser.

- **Built-in interactive report mode** produces an executive-ready HTML5 report with auto-computed KPI cards, real-time search, column sorting, pagination, CSV export, and print/PDF styling.
- **Custom HTML template mode** renders your own HTML/CSS/JavaScript shell with the serialised JSON dataset and metadata tokens (`{{REPORT_TITLE}}`, `{{ROW_COUNT}}`, `{{COLUMN_COUNT}}`, `{{GENERATED_AT}}`, and `{{GROUP_VALUE}}`) populated — as shown below using the bundled [custom_report_shell.html](Samples/data/HTMLReport/custom_report_shell.html) template:

![Example HTML Report Output](Resources/Report.png)

## Example Workflow

After installing the `.yxi`, click **Open Example** on the **HTML Report** tool palette card, or navigate in Alteryx Designer to **Help > Sample Workflows > Learn one tool at a time > Laboratory > HTML Report Example Workflow**.

![HTML Report Example Workflow](Resources/Example.png)

## Development and Building

### Run Unit Tests

```powershell
.\.venv\Scripts\python.exe -m pytest .\backend\tests -p no:cacheprovider
```

### Start the React UI Dev Harness

```powershell
npm ci --prefix .\ui\HTMLReport
npm start --prefix .\ui\HTMLReport
```

### Build and Verify the `.yxi` Package

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Resources\Build-YXI.ps1 -Version "1.0.0"
```

The build script runs the Python unit tests, builds the production React UI bundle, packages the tool via `ayx_plugin_cli`, prunes unnecessary files, bundles localised sample workflows, and verifies the resulting `HTMLReport_v<version>.yxi` archive using [Resources/Test-YXI.ps1](Resources/Test-YXI.ps1).

GitHub Releases are automated via [.github/workflows/release.yml](.github/workflows/release.yml) when pushing a semantic version tag (`v*`) or triggering the workflow manually.

## Requirements

- **Runtime**: Alteryx Designer Desktop 2024.1+ with AMP Engine enabled (`ayx-python-sdk==2.6.1` is bundled inside the `.yxi` package).
- **Build and Packaging**: Python 3.13, `ayx-plugin-cli==1.4.0` (`click==8.1.7`), Node.js 18+ (22 LTS recommended), and PowerShell 7 (`pwsh`) or Windows PowerShell 5.1.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
