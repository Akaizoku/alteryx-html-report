"""Alteryx Platform SDK v2 tool that builds interactive offline HTML reports from any data stream."""

from __future__ import annotations

import base64
from collections import OrderedDict
from datetime import date, datetime, time, timezone
from decimal import Decimal
import html
import json
import math
from pathlib import Path
import re
from typing import Any

from ayx_python_sdk.core import PluginV2
from ayx_python_sdk.providers.amp_provider.amp_provider_v2 import AMPProviderV2
import pyarrow as pa
from pyarrow import Table


INPUT_ANCHOR_NAME = "Input"
DEFAULT_PLACEHOLDER_TOKEN = "{{JSON_DATA}}"
DEFAULT_REPORT_TITLE = "HTML Report"
SUPPORTED_TEMPLATE_EXTENSIONS = frozenset({".html", ".htm"})
SUPPORTED_OUTPUT_EXTENSIONS = frozenset({".html", ".htm"})
URL_SCHEME_PATTERN = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*://|data:)", re.IGNORECASE)
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def extract_configured_value(configuration_value: Any) -> str:
    """Extract a trimmed string from a plain config value or Designer dependency dict."""
    if isinstance(configuration_value, dict):
        configuration_value = configuration_value.get("#text", "")

    if configuration_value is None:
        return ""

    raw = str(configuration_value).strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {'"', "'"}:
        raw = raw[1:-1].strip()
    return raw


def parse_bool_config(value: Any, default: bool = False) -> bool:
    """Parse a boolean configuration value from XML/JSON string or bool."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = extract_configured_value(value).lower()
    if text in {"true", "1", "yes", "on"}:
        return True
    if text in {"false", "0", "no", "off"}:
        return False
    return default


def resolve_local_path(
    configured_path: str,
    workflow_dir: str | Path | None = None,
    *,
    must_exist: bool = False,
) -> Path:
    """Resolve and sanitise a local file path relative to workflow_dir or CWD."""
    cleaned = extract_configured_value(configured_path)
    if not cleaned:
        raise ValueError("File path cannot be empty.")

    if URL_SCHEME_PATTERN.match(cleaned):
        raise ValueError(f"URLs are not supported: '{cleaned}'. Provide a local file path.")

    candidate = Path(cleaned).expanduser()
    if not candidate.is_absolute():
        if workflow_dir:
            wf_candidate = Path(workflow_dir) / candidate
            if must_exist:
                if wf_candidate.exists():
                    resolved = wf_candidate.resolve(strict=True)
                else:
                    resolved = candidate.resolve(strict=True)
            else:
                resolved = wf_candidate.resolve(strict=False)
        else:
            resolved = candidate.resolve(strict=must_exist)
    else:
        resolved = candidate.resolve(strict=must_exist)

    if must_exist and not resolved.is_file():
        raise ValueError(f"The selected path is not a file: {resolved}")

    return resolved


def validate_template_path(
    configured_path: str, workflow_dir: str | Path | None = None
) -> Path:
    """Resolve and validate an HTML template file path."""
    if not extract_configured_value(configured_path):
        raise ValueError(
            "Select an HTML template file or switch Report Mode to Built-in interactive report."
        )
    resolved = resolve_local_path(configured_path, workflow_dir=workflow_dir, must_exist=True)
    if resolved.suffix.lower() not in SUPPORTED_TEMPLATE_EXTENSIONS:
        raise ValueError(
            f"Unsupported template extension '{resolved.suffix or '<none>'}'. "
            "Use an .html or .htm template file."
        )
    return resolved


def validate_output_path(
    configured_path: str, workflow_dir: str | Path | None = None
) -> Path:
    """Resolve and validate the destination HTML report file path."""
    if not extract_configured_value(configured_path):
        raise ValueError("Specify an output HTML report file path before running the workflow.")
    resolved = resolve_local_path(configured_path, workflow_dir=workflow_dir, must_exist=False)
    if resolved.suffix.lower() not in SUPPORTED_OUTPUT_EXTENSIONS:
        raise ValueError(
            f"Output file must end with .html or .htm (got '{resolved.suffix or '<none>'}')."
        )
    return resolved


def sanitize_group_filename(group_value: Any) -> str:
    """Convert a group key into a safe filename fragment."""
    if group_value is None:
        return "Ungrouped"
    text = str(group_value).strip()
    if not text:
        return "Ungrouped"
    cleaned = INVALID_FILENAME_CHARS.sub("_", text)
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._")
    return cleaned[:80] if cleaned else "Ungrouped"


def build_group_output_path(base_output_path: Path, group_value: Any) -> Path:
    """Derive a per-group HTML report path from the base OutputPath."""
    slug = sanitize_group_filename(group_value)
    raw = str(base_output_path)
    if "{group}" in raw:
        return Path(raw.replace("{group}", slug))
    return base_output_path.with_name(f"{base_output_path.stem}_{slug}{base_output_path.suffix}")


def _to_json_safe(value: Any) -> Any:
    """Convert a PyArrow/Python scalar or container into a strictly valid JSON value."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, Decimal):
        if value.is_nan() or value.is_infinite():
            return None
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, dict):
        return {str(k): _to_json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json_safe(v) for v in value]
    return value


def serialize_records_to_json(
    records: list[dict[str, Any]], *, pretty: bool = False
) -> str:
    """Serialise record dicts to script-safe, strictly valid UTF-8 JSON."""
    safe_records = [
        {str(key): _to_json_safe(val) for key, val in row.items()}
        for row in records
    ]
    if pretty:
        payload = json.dumps(safe_records, ensure_ascii=False, indent=2)
    else:
        payload = json.dumps(safe_records, ensure_ascii=False, separators=(",", ":"))

    # Prevent </script> injection and JS line-terminator syntax errors inside <script> tags.
    return (
        payload.replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_custom_template(
    template_html: str,
    json_payload: str,
    placeholder_token: str = DEFAULT_PLACEHOLDER_TOKEN,
    *,
    report_title: str = DEFAULT_REPORT_TITLE,
    generated_at: str = "",
    row_count: int = 0,
    column_count: int = 0,
    group_value: str = "",
) -> tuple[str, bool]:
    """Inject JSON and metadata tokens into a custom HTML template.

    Returns (rendered_html, placeholder_found).
    """
    token = placeholder_token or DEFAULT_PLACEHOLDER_TOKEN
    placeholder_found = token in template_html
    rendered = template_html.replace(token, json_payload) if placeholder_found else template_html

    metadata_tokens = {
        "{{REPORT_TITLE}}": html.escape(report_title or DEFAULT_REPORT_TITLE, quote=True),
        "{{GENERATED_AT}}": html.escape(generated_at, quote=True),
        "{{ROW_COUNT}}": str(row_count),
        "{{COLUMN_COUNT}}": str(column_count),
        "{{GROUP_VALUE}}": html.escape(group_value, quote=True),
    }
    for meta_token, meta_val in metadata_tokens.items():
        if meta_token in rendered:
            rendered = rendered.replace(meta_token, meta_val)

    return rendered, placeholder_found


def render_builtin_report(
    json_payload: str,
    *,
    report_title: str = DEFAULT_REPORT_TITLE,
    generated_at: str = "",
    row_count: int = 0,
    column_count: int = 0,
    group_value: str = "",
) -> str:
    """Render a self-contained, offline, Alteryx-branded interactive HTML report."""
    safe_title = html.escape(report_title or DEFAULT_REPORT_TITLE, quote=True)
    safe_generated = html.escape(generated_at, quote=True)
    safe_group = html.escape(group_value, quote=True)
    subtitle_parts = [f"{row_count:,} rows", f"{column_count:,} columns"]
    if safe_group:
        subtitle_parts.insert(0, f"Group: {safe_group}")
    if safe_generated:
        subtitle_parts.append(f"Generated {safe_generated}")
    subtitle_html = " &middot; ".join(subtitle_parts)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{safe_title}</title>
<style>
  :root {{
    --snow: #FFFFFF;
    --dove: #F0F0F0;
    --slate: #1E1E1E;
    --slate-muted: #555555;
    --ocean: #006FE5;
    --ocean-dark: #0055B3;
    --border: #D9D9D9;
    --sunrise: linear-gradient(45deg, #FFC500 0%, #F569FF 100%);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: Inter, Arial, sans-serif;
    background: var(--dove);
    color: var(--slate);
    line-height: 1.45;
  }}
  .accent-bar {{ height: 4px; width: 100%; background: var(--sunrise); }}
  header {{
    background: var(--slate);
    color: var(--snow);
    padding: 24px 32px;
  }}
  .header-inner {{
    max-width: 1360px;
    margin: 0 auto;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
  }}
  .eyebrow {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: #FFC500;
    margin-bottom: 4px;
  }}
  h1 {{ margin: 0; font-size: 24px; font-weight: 700; }}
  .subtitle {{ margin-top: 6px; font-size: 13px; color: #D4D4D4; }}
  .actions {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .btn {{
    appearance: none;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 8px 14px;
    font-family: inherit;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
  }}
  .btn-primary {{ background: var(--ocean); color: var(--snow); }}
  .btn-primary:hover {{ background: var(--ocean-dark); }}
  .btn-secondary {{ background: transparent; color: var(--snow); border-color: #666666; }}
  .btn-secondary:hover {{ border-color: var(--snow); }}
  main {{ max-width: 1360px; margin: 24px auto; padding: 0 32px 48px; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 16px;
    margin-bottom: 24px;
  }}
  .kpi-card {{
    background: var(--snow);
    border-radius: 6px;
    padding: 16px 20px;
    border-top: 3px solid var(--ocean);
    box-shadow: 0 1px 3px rgba(30, 30, 30, 0.08);
  }}
  .kpi-label {{
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--slate-muted);
    margin-bottom: 6px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }}
  .kpi-value {{ font-size: 22px; font-weight: 700; color: var(--slate); }}
  .kpi-sub {{ font-size: 12px; color: var(--slate-muted); margin-top: 2px; }}
  .panel {{
    background: var(--snow);
    border-radius: 6px;
    box-shadow: 0 1px 3px rgba(30, 30, 30, 0.08);
    overflow: hidden;
  }}
  .toolbar {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    padding: 16px 20px;
    border-bottom: 1px solid var(--border);
  }}
  .search-input {{
    flex: 1 1 260px;
    max-width: 420px;
    padding: 8px 12px;
    border: 1px solid var(--border);
    border-radius: 4px;
    font-family: inherit;
    font-size: 13px;
  }}
  .search-input:focus {{ outline: 2px solid var(--ocean); border-color: var(--ocean); }}
  .toolbar-right {{ display: flex; align-items: center; gap: 12px; font-size: 13px; color: var(--slate-muted); }}
  select {{
    padding: 6px 8px;
    border: 1px solid var(--border);
    border-radius: 4px;
    font-family: inherit;
    font-size: 13px;
    background: var(--snow);
  }}
  .table-wrap {{ width: 100%; overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{
    padding: 10px 14px;
    text-align: left;
    border-bottom: 1px solid #EAEAEA;
    white-space: nowrap;
  }}
  th {{
    background: #FAFAFA;
    font-weight: 700;
    cursor: pointer;
    user-select: none;
    position: sticky;
    top: 0;
  }}
  th:hover {{ background: var(--dove); }}
  th.num, td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  tbody tr:hover {{ background: #F7FAFF; }}
  .empty-state {{
    padding: 48px 24px;
    text-align: center;
    color: var(--slate-muted);
    font-size: 14px;
  }}
  .pager {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 12px 20px;
    border-top: 1px solid var(--border);
    font-size: 13px;
    color: var(--slate-muted);
  }}
  .pager-btns {{ display: flex; gap: 8px; }}
  .pager-btn {{
    padding: 6px 12px;
    border: 1px solid var(--border);
    background: var(--snow);
    border-radius: 4px;
    cursor: pointer;
    font-family: inherit;
    font-size: 12px;
    font-weight: 600;
  }}
  .pager-btn:disabled {{ opacity: 0.45; cursor: not-allowed; }}
  @media print {{
    .actions, .toolbar, .pager {{ display: none !important; }}
    body {{ background: var(--snow); }}
    main {{ margin: 0; padding: 16px 0; }}
  }}
</style>
</head>
<body>
<div class="accent-bar"></div>
<header>
  <div class="header-inner">
    <div>
      <div class="eyebrow">HTML Report</div>
      <h1>{safe_title}</h1>
      <div class="subtitle">{subtitle_html}</div>
    </div>
    <div class="actions">
      <button class="btn btn-primary" id="exportCsvBtn" type="button">Export CSV</button>
      <button class="btn btn-secondary" onclick="window.print()" type="button">Print / PDF</button>
    </div>
  </div>
</header>
<main>
  <section class="kpi-grid" id="kpiGrid"></section>
  <section class="panel">
    <div class="toolbar">
      <input class="search-input" id="searchInput" type="search" placeholder="Search all columns..." aria-label="Search table" />
      <div class="toolbar-right">
        <span id="matchSummary"></span>
        <label>Rows:
          <select id="pageSizeSelect">
            <option value="25" selected>25</option>
            <option value="50">50</option>
            <option value="100">100</option>
            <option value="0">All</option>
          </select>
        </label>
      </div>
    </div>
    <div class="table-wrap" id="tableWrap"></div>
    <div class="pager">
      <span id="pageInfo"></span>
      <div class="pager-btns">
        <button class="pager-btn" id="prevBtn" type="button">Previous</button>
        <button class="pager-btn" id="nextBtn" type="button">Next</button>
      </div>
    </div>
  </section>
</main>
<script>
const REPORT_DATA = {json_payload};
(function () {{
  const data = Array.isArray(REPORT_DATA) ? REPORT_DATA : [];
  const columns = data.length > 0 ? Object.keys(data[0]) : [];
  const numericCols = columns.filter(col =>
    data.some(r => typeof r[col] === 'number' && Number.isFinite(r[col])) &&
    data.every(r => r[col] === null || r[col] === undefined || typeof r[col] === 'number')
  );

  let searchTerm = '';
  let sortCol = null;
  let sortAsc = true;
  let pageSize = 25;
  let page = 1;

  const fmtNum = v => typeof v === 'number'
    ? v.toLocaleString(undefined, {{ maximumFractionDigits: 2 }})
    : (v === null || v === undefined ? '' : String(v));

  const esc = s => String(s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

  function renderKpis(rows) {{
    const grid = document.getElementById('kpiGrid');
    const cards = [
      {{ label: 'Records', value: rows.length.toLocaleString(), sub: data.length !== rows.length ? 'of ' + data.length.toLocaleString() + ' total' : 'All records' }},
      {{ label: 'Columns', value: columns.length.toLocaleString(), sub: numericCols.length + ' numeric' }}
    ];
    numericCols.slice(0, 3).forEach(col => {{
      const vals = rows.map(r => r[col]).filter(v => typeof v === 'number' && Number.isFinite(v));
      const sum = vals.reduce((a, b) => a + b, 0);
      const avg = vals.length ? sum / vals.length : 0;
      cards.push({{
        label: 'Sum: ' + col,
        value: fmtNum(sum),
        sub: 'Avg ' + fmtNum(avg)
      }});
    }});
    grid.innerHTML = cards.map(c =>
      '<div class="kpi-card"><div class="kpi-label">' + esc(c.label) +
      '</div><div class="kpi-value">' + esc(c.value) +
      '</div><div class="kpi-sub">' + esc(c.sub) + '</div></div>'
    ).join('');
  }}

  function getFilteredSorted() {{
    const q = searchTerm.trim().toLowerCase();
    let rows = q
      ? data.filter(r => columns.some(c => String(r[c] ?? '').toLowerCase().includes(q)))
      : data.slice();
    if (sortCol !== null) {{
      const isNum = numericCols.includes(sortCol);
      rows.sort((a, b) => {{
        const va = a[sortCol], vb = b[sortCol];
        if (va === vb) return 0;
        if (va === null || va === undefined) return 1;
        if (vb === null || vb === undefined) return -1;
        const cmp = isNum ? (va - vb) : String(va).localeCompare(String(vb));
        return sortAsc ? cmp : -cmp;
      }});
    }}
    return rows;
  }}

  function render() {{
    const rows = getFilteredSorted();
    renderKpis(rows);
    document.getElementById('matchSummary').textContent =
      rows.length.toLocaleString() + ' matching row' + (rows.length === 1 ? '' : 's');

    const wrap = document.getElementById('tableWrap');
    if (columns.length === 0 || rows.length === 0) {{
      wrap.innerHTML = '<div class="empty-state">No records to display.</div>';
      document.getElementById('pageInfo').textContent = 'Page 0 of 0';
      document.getElementById('prevBtn').disabled = true;
      document.getElementById('nextBtn').disabled = true;
      return;
    }}

    const totalPages = pageSize > 0 ? Math.max(1, Math.ceil(rows.length / pageSize)) : 1;
    if (page > totalPages) page = totalPages;
    const start = pageSize > 0 ? (page - 1) * pageSize : 0;
    const slice = pageSize > 0 ? rows.slice(start, start + pageSize) : rows;

    const headHtml = '<thead><tr>' + columns.map(c => {{
      const isNum = numericCols.includes(c);
      const arrow = sortCol === c ? (sortAsc ? ' &#9650;' : ' &#9660;') : '';
      return '<th class="' + (isNum ? 'num' : '') + '" data-col="' + esc(c) + '">' + esc(c) + arrow + '</th>';
    }}).join('') + '</tr></thead>';

    const bodyHtml = '<tbody>' + slice.map(r =>
      '<tr>' + columns.map(c => {{
        const isNum = numericCols.includes(c);
        return '<td class="' + (isNum ? 'num' : '') + '">' + esc(fmtNum(r[c])) + '</td>';
      }}).join('') + '</tr>'
    ).join('') + '</tbody>';

    wrap.innerHTML = '<table>' + headHtml + bodyHtml + '</table>';
    wrap.querySelectorAll('th').forEach(th => {{
      th.addEventListener('click', () => {{
        const col = th.getAttribute('data-col');
        if (sortCol === col) sortAsc = !sortAsc;
        else {{ sortCol = col; sortAsc = true; }}
        render();
      }});
    }});

    document.getElementById('pageInfo').textContent =
      'Showing ' + (start + 1).toLocaleString() + '-' + (start + slice.length).toLocaleString() +
      ' of ' + rows.length.toLocaleString() + ' (Page ' + page + ' of ' + totalPages + ')';
    document.getElementById('prevBtn').disabled = page <= 1;
    document.getElementById('nextBtn').disabled = page >= totalPages;
  }}

  document.getElementById('searchInput').addEventListener('input', e => {{
    searchTerm = e.target.value;
    page = 1;
    render();
  }});
  document.getElementById('pageSizeSelect').addEventListener('change', e => {{
    pageSize = Number(e.target.value) || 0;
    page = 1;
    render();
  }});
  document.getElementById('prevBtn').addEventListener('click', () => {{ page = Math.max(1, page - 1); render(); }});
  document.getElementById('nextBtn').addEventListener('click', () => {{ page += 1; render(); }});
  document.getElementById('exportCsvBtn').addEventListener('click', () => {{
    const rows = getFilteredSorted();
    const csvCell = v => '"' + String(v ?? '').replace(/"/g, '""') + '"';
    const lines = [columns.map(csvCell).join(',')].concat(
      rows.map(r => columns.map(c => csvCell(r[c])).join(','))
    );
    const blob = new Blob([lines.join('\\r\\n')], {{ type: 'text/csv;charset=utf-8;' }});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'report_data.csv';
    a.click();
    URL.revokeObjectURL(a.href);
  }});

  render();
}})();
</script>
</body>
</html>
"""


def emit_file_output_message(
    provider: AMPProviderV2, output_path: Path, display_message: str
) -> None:
    """Emit an Alteryx FileOutput hyperlink message (clickable in Designer Results window)."""
    formatted = f"{output_path}|{display_message}"
    push_ctrl_out = getattr(provider.io, "push_ctrl_out", None)
    if callable(push_ctrl_out):
        from ayx_python_sdk.providers.amp_provider.resources.generated.output_message_data_pb2 import (
            OutputMessageData,
            OutputMessagePriorityFlags,
            OutputMessageTypes,
        )
        from ayx_python_sdk.providers.amp_provider.resources.generated.sdk_tool_service_v2_pb2 import (
            ControlOut,
        )

        msg = ControlOut(
            output_message=OutputMessageData(
                message_type=OutputMessageTypes.OMT_FileOutput,
                message=formatted,
                priority=OutputMessagePriorityFlags.OMPF_None,
            )
        )
        push_ctrl_out(msg)
        return

    provider.io.info(display_message)


def _is_update_only(environment: Any) -> bool:
    """Safely check whether Designer is running in update-only metadata mode."""
    if environment is None:
        return False
    try:
        return bool(environment.update_only)
    except (AttributeError, RuntimeError):
        return False


def _get_workflow_dir(environment: Any) -> str | None:
    """Safely retrieve the current workflow directory from the SDK environment."""
    if environment is None:
        return None
    try:
        wf_dir = environment.workflow_dir
        return str(wf_dir) if wf_dir else None
    except (AttributeError, RuntimeError):
        return None


class HTMLReport(PluginV2):
    """Serialise any incoming data stream to safe JSON and write offline HTML reports."""

    def __init__(self, provider: AMPProviderV2) -> None:
        self.provider = provider
        config = getattr(provider, "tool_config", None) or {}

        self.template_path_cfg = extract_configured_value(config.get("TemplatePath", ""))
        self.output_path_cfg = extract_configured_value(config.get("OutputPath", ""))
        self.placeholder_token = (
            extract_configured_value(config.get("PlaceholderToken", ""))
            or DEFAULT_PLACEHOLDER_TOKEN
        )
        self.report_title = (
            extract_configured_value(config.get("ReportTitle", ""))
            or DEFAULT_REPORT_TITLE
        )
        self.group_field = extract_configured_value(config.get("GroupField", ""))
        self.pretty_json = parse_bool_config(config.get("PrettyJson", False), default=False)

        raw_mode = extract_configured_value(config.get("ReportMode", "")).lower()
        if raw_mode in {"template", "builtin"}:
            self.report_mode = raw_mode
        else:
            self.report_mode = "template" if self.template_path_cfg else "builtin"

        self.input_anchor = self.provider.incoming_anchors[INPUT_ANCHOR_NAME]
        self.has_input_connection: bool = len(self.input_anchor) > 0
        self._batches: list[Table] = []

    def on_record_batch(self, batch: Table | pa.RecordBatch, anchor: Any) -> None:
        """Buffer incoming batches so the full stream can be serialised in on_complete."""
        if batch.num_rows > 0:
            table = (
                pa.Table.from_batches([batch])
                if isinstance(batch, pa.RecordBatch)
                else batch
            )
            self._batches.append(table)

    def on_incoming_connection_complete(self, anchor: Any) -> None:
        """No-op hook; report generation happens once in on_complete."""

    def _write_one_report(
        self,
        records: list[dict[str, Any]],
        column_count: int,
        output_path: Path,
        template_html: str | None,
        generated_at: str,
        group_value: str = "",
    ) -> Path:
        """Render, write, and log a clickable hyperlink for a single HTML report file."""
        json_payload = serialize_records_to_json(records, pretty=self.pretty_json)
        if self.report_mode == "template":
            assert template_html is not None
            rendered_html, placeholder_found = render_custom_template(
                template_html,
                json_payload,
                placeholder_token=self.placeholder_token,
                report_title=self.report_title,
                generated_at=generated_at,
                row_count=len(records),
                column_count=column_count,
                group_value=group_value,
            )
            if not placeholder_found:
                self.provider.io.warn(
                    f"Placeholder token '{self.placeholder_token}' was not found in template. "
                    "The output HTML file was written without injecting JSON data."
                )
        else:
            rendered_html = render_builtin_report(
                json_payload,
                report_title=self.report_title,
                generated_at=generated_at,
                row_count=len(records),
                column_count=column_count,
                group_value=group_value,
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered_html, encoding="utf-8", newline="\n")

        row_word = "record" if len(records) == 1 else "records"
        if group_value:
            msg = f'Group "{group_value}": {len(records):,} {row_word} written to "{output_path}"'
        else:
            msg = f'{len(records):,} {row_word} written to "{output_path}"'
        emit_file_output_message(self.provider, output_path, msg)
        return output_path

    def on_complete(self) -> None:
        """Finalise report generation and log clickable output links."""
        if _is_update_only(getattr(self.provider, "environment", None)):
            return

        workflow_dir = _get_workflow_dir(getattr(self.provider, "environment", None))
        generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        try:
            base_output_path = validate_output_path(
                self.output_path_cfg, workflow_dir=workflow_dir
            )
            template_html: str | None = None
            if self.report_mode == "template":
                template_path = validate_template_path(
                    self.template_path_cfg, workflow_dir=workflow_dir
                )
                template_html = template_path.read_text(encoding="utf-8-sig")
        except Exception as exc:
            self.provider.io.error(f"HTML Report configuration error: {exc}")
            return

        if not self.has_input_connection or not self._batches:
            try:
                self._write_one_report(
                    records=[],
                    column_count=0,
                    output_path=base_output_path,
                    template_html=template_html,
                    generated_at=generated_at,
                )
            except Exception as exc:
                self.provider.io.error(f"HTML Report failed: {exc}")
            return

        combined = pa.concat_tables(self._batches)
        num_rows = combined.num_rows
        num_cols = combined.num_columns
        records = combined.to_pylist()

        if self.group_field:
            if self.group_field not in combined.schema.names:
                self.provider.io.error(
                    f"HTML Report configuration error: Configured group field "
                    f"'{self.group_field}' was not found in the incoming data."
                )
                return

            grouped_indices: OrderedDict[Any, list[int]] = OrderedDict()
            for idx, row in enumerate(records):
                key = row.get(self.group_field)
                grouped_indices.setdefault(key, []).append(idx)

            files_written = 0
            for group_key, indices in grouped_indices.items():
                group_records = [records[i] for i in indices]
                group_out_path = build_group_output_path(base_output_path, group_key)
                group_label = (
                    "Ungrouped"
                    if group_key is None or str(group_key).strip() == ""
                    else str(group_key)
                )
                try:
                    self._write_one_report(
                        records=group_records,
                        column_count=num_cols,
                        output_path=group_out_path,
                        template_html=template_html,
                        generated_at=generated_at,
                        group_value=group_label,
                    )
                    files_written += 1
                except Exception as exc:
                    self.provider.io.error(
                        f"HTML Report failed for group '{group_label}': {exc}"
                    )

            self.provider.io.info(
                f"HTML Report ({self.report_mode} mode): generated {files_written} grouped "
                f"report(s) covering {num_rows:,} record(s)."
            )
            return

        try:
            self._write_one_report(
                records=records,
                column_count=num_cols,
                output_path=base_output_path,
                template_html=template_html,
                generated_at=generated_at,
            )
        except Exception as exc:
            self.provider.io.error(f"HTML Report failed: {exc}")
