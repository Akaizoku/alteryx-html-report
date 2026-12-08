"""Unit tests for the HTML Report Platform SDK v2 tool."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from html import escape
import json
from pathlib import Path
from unittest.mock import patch

from ayx_python_sdk.core.constants import Anchor
from ayx_python_sdk.core.testing import SdkToolTestService
import pyarrow as pa
import pytest

from ayx_plugins.html_report import (
    HTMLReport,
    build_group_output_path,
    extract_configured_value,
    render_builtin_report,
    render_custom_template,
    sanitize_group_filename,
    serialize_records_to_json,
    validate_output_path,
    validate_template_path,
)


def _build_service(
    *,
    config: dict[str, str],
    input_schema: pa.Schema | None = None,
) -> SdkToolTestService:
    xml_parts = ["<Configuration>"]
    for key, value in config.items():
        xml_parts.append(f"<{key}>{escape(str(value))}</{key}>")
    xml_parts.append("</Configuration>")
    input_anchor_config = {"Input": input_schema} if input_schema is not None else {}
    service = SdkToolTestService(
        plugin_class=HTMLReport,
        config_mock="".join(xml_parts),
        input_anchor_config=input_anchor_config,
        output_anchor_config={},
    )
    # SdkToolTestService.MAPPING only lists indices 0..3; extend it for OMT_FileOutput (9).
    service.MAPPING = {
        0: "NONE",
        1: "INFO",
        2: "WARNING",
        3: "ERROR",
        8: "FILE_INPUT",
        9: "FILE_OUTPUT",
    }
    return service


def _sample_template(placeholder: str = "{{JSON_DATA}}") -> str:
    return (
        "<!DOCTYPE html><html><head><title>{{REPORT_TITLE}}</title></head>"
        "<body><h1>{{REPORT_TITLE}} ({{GROUP_VALUE}})</h1>"
        "<p>Rows: {{ROW_COUNT}} | Cols: {{COLUMN_COUNT}} | At: {{GENERATED_AT}}</p>"
        f"<script>const REPORT_DATA = {placeholder};</script></body></html>"
    )


def test_serialize_records_preserves_types_and_escapes_script_tags() -> None:
    records = [
        {
            "ZipCode": "00123",
            "Amount": 1250.5,
            "BadFloat": float("nan"),
            "InfFloat": float("inf"),
            "Exact": Decimal("42.75"),
            "Approved": True,
            "EmptyVal": None,
            "AsOfDate": date(2026, 3, 31),
            "Timestamp": datetime(2026, 3, 31, 12, 30, tzinfo=timezone.utc),
            "Note": "Break </script><script>alert(1)</script> line\u2028sep",
        }
    ]
    raw = serialize_records_to_json(records)
    assert "</script>" not in raw
    assert "<\\/script>" in raw
    assert "\\u2028" in raw

    parsed = json.loads(raw)
    row = parsed[0]
    assert row["ZipCode"] == "00123"
    assert isinstance(row["ZipCode"], str)
    assert row["Amount"] == 1250.5
    assert row["BadFloat"] is None
    assert row["InfFloat"] is None
    assert row["Exact"] == 42.75
    assert row["Approved"] is True
    assert row["EmptyVal"] is None
    assert row["AsOfDate"] == "2026-03-31"
    assert row["Timestamp"].startswith("2026-03-31T12:30:00")
    assert "</script>" in row["Note"]


def test_path_sanitization_and_url_rejection(tmp_path: Path) -> None:
    tpl = tmp_path / "shell.html"
    tpl.write_text(_sample_template(), encoding="utf-8")

    assert extract_configured_value({"#text": f'  "{tpl}"  '}) == str(tpl)
    resolved_tpl = validate_template_path({"#text": f'"{tpl.name}"'}, workflow_dir=tmp_path)
    assert resolved_tpl == tpl.resolve()

    out_resolved = validate_output_path("sub/dir/report.html", workflow_dir=tmp_path)
    assert out_resolved == (tmp_path / "sub" / "dir" / "report.html").resolve(strict=False)

    with pytest.raises(ValueError, match="URLs are not supported"):
        validate_template_path("https://example.com/report.html")
    with pytest.raises(ValueError, match="URLs are not supported"):
        validate_output_path("data:text/html,<h1>hi</h1>")
    with pytest.raises(ValueError, match=r"\.html or \.htm"):
        validate_output_path(str(tmp_path / "report.txt"))


def test_group_filename_sanitization_and_output_paths(tmp_path: Path) -> None:
    assert sanitize_group_filename("EMEA / UK: North") == "EMEA___UK__North"
    assert sanitize_group_filename(None) == "Ungrouped"
    assert sanitize_group_filename("   ") == "Ungrouped"

    base = tmp_path / "Executive_Report.html"
    assert build_group_output_path(base, "EMEA") == tmp_path / "Executive_Report_EMEA.html"

    tokenized = tmp_path / "Report_{group}_2026.html"
    assert build_group_output_path(tokenized, "APAC") == tmp_path / "Report_APAC_2026.html"


def test_connected_custom_template_multi_batch_logs_hyperlink(tmp_path: Path) -> None:
    tpl_path = tmp_path / "template.html"
    tpl_path.write_text(_sample_template("{{LIVE_DATA}}"), encoding="utf-8")
    out_path = tmp_path / "nested" / "output" / "live_report.html"

    batch1 = pa.Table.from_pydict(
        {"Entity": ["UK01", "DE02"], "Variance": [120.5, -45.0], "Matched": [True, False]}
    )
    batch2 = pa.Table.from_pydict(
        {"Entity": ["FR03"], "Variance": [0.0], "Matched": [True]}
    )

    plugin_service = _build_service(
        input_schema=batch1.schema,
        config={
            "ReportMode": "template",
            "TemplatePath": str(tpl_path),
            "OutputPath": str(out_path),
            "PlaceholderToken": "{{LIVE_DATA}}",
            "ReportTitle": "Q1 Financial Control",
            "PrettyJson": "True",
        },
    )

    logged: list[tuple[Path, str]] = []
    with patch(
        "ayx_plugins.html_report.emit_file_output_message",
        side_effect=lambda _prov, path, msg: logged.append((path, msg)),
    ):
        plugin_service.run_on_record_batch(batch1, Anchor("Input", "1"))
        plugin_service.run_on_record_batch(batch2, Anchor("Input", "1"))
        plugin_service.run_on_incoming_connection_complete(Anchor("Input", "1"))
        plugin_service.run_on_complete()

    assert out_path.is_file()
    html_text = out_path.read_text(encoding="utf-8")
    assert "Q1 Financial Control" in html_text
    assert "Rows: 3 | Cols: 3" in html_text
    assert '"Entity": "UK01"' in html_text
    assert '"Entity": "FR03"' in html_text
    assert "{{LIVE_DATA}}" not in html_text
    assert len(logged) == 1
    assert logged[0][0] == out_path.resolve()
    assert "3 records written" in logged[0][1]


def test_connected_builtin_report_offline_and_branded(tmp_path: Path) -> None:
    out_path = tmp_path / "builtin_report.html"
    batch = pa.Table.from_pydict(
        {"Region": ["EMEA", "AMER"], "Revenue": [50000, 75000]}
    )

    plugin_service = _build_service(
        input_schema=batch.schema,
        config={
            "ReportMode": "builtin",
            "OutputPath": str(out_path),
            "ReportTitle": "Executive Summary",
        },
    )

    plugin_service.run_on_record_batch(batch, Anchor("Input", "1"))
    plugin_service.run_on_complete()

    assert out_path.is_file()
    html_text = out_path.read_text(encoding="utf-8")
    assert "Executive Summary" in html_text
    assert "#006FE5" in html_text
    assert "#FFC500" in html_text
    assert "https://" not in html_text
    assert '"Region":"EMEA"' in html_text


def test_connected_group_by_splits_reports_and_logs_all_links(tmp_path: Path) -> None:
    out_path = tmp_path / "Regional_Report.html"
    batch = pa.Table.from_pydict(
        {
            "Region": ["EMEA", "AMER", "EMEA", None],
            "Account": ["A1", "A2", "A3", "A4"],
            "Amount": [100, 200, 300, 50],
        }
    )

    plugin_service = _build_service(
        input_schema=batch.schema,
        config={
            "ReportMode": "builtin",
            "OutputPath": str(out_path),
            "ReportTitle": "Regional Sales",
            "GroupField": "Region",
        },
    )

    logged: list[tuple[Path, str]] = []
    with patch(
        "ayx_plugins.html_report.emit_file_output_message",
        side_effect=lambda _prov, path, msg: logged.append((path, msg)),
    ):
        plugin_service.run_on_record_batch(batch, Anchor("Input", "1"))
        plugin_service.run_on_complete()

    emea_path = tmp_path / "Regional_Report_EMEA.html"
    amer_path = tmp_path / "Regional_Report_AMER.html"
    ungrouped_path = tmp_path / "Regional_Report_Ungrouped.html"

    assert emea_path.is_file()
    assert amer_path.is_file()
    assert ungrouped_path.is_file()
    assert '"Account":"A1"' in emea_path.read_text(encoding="utf-8")
    assert '"Account":"A3"' in emea_path.read_text(encoding="utf-8")
    assert '"Account":"A2"' not in emea_path.read_text(encoding="utf-8")
    assert [p for p, _ in logged] == [
        emea_path.resolve(),
        amer_path.resolve(),
        ungrouped_path.resolve(),
    ]


def test_standalone_happy_path_and_error_path(tmp_path: Path) -> None:
    out_path = tmp_path / "standalone.html"
    plugin_service = _build_service(
        config={
            "ReportMode": "builtin",
            "OutputPath": str(out_path),
            "ReportTitle": "Empty Preview",
        },
    )
    plugin_service.run_on_complete()
    assert out_path.is_file()

    # Error path: missing output path logs an error without crashing
    err_service = _build_service(
        config={"ReportMode": "builtin", "OutputPath": ""},
    )
    err_service.run_on_complete()


def test_render_custom_template_detects_missing_placeholder() -> None:
    rendered, found = render_custom_template(
        "<html><body>No token here</body></html>",
        "[1,2,3]",
        placeholder_token="{{JSON_DATA}}",
    )
    assert found is False
    assert rendered == "<html><body>No token here</body></html>"


def test_render_builtin_report_escapes_title_html() -> None:
    html_doc = render_builtin_report(
        "[]",
        report_title='<script>alert("xss")</script>',
        generated_at="2026-01-01",
        row_count=0,
        column_count=0,
    )
    assert '<script>alert("xss")</script>' not in html_doc
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html_doc


def test_emit_file_output_message_uses_omt_file_output(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from ayx_python_sdk.providers.amp_provider.resources.generated.output_message_data_pb2 import (
        OutputMessageTypes,
    )
    from ayx_plugins.html_report import emit_file_output_message

    pushed = []
    mock_provider = SimpleNamespace(io=SimpleNamespace(push_ctrl_out=pushed.append))
    out_file = tmp_path / "demo.html"
    emit_file_output_message(mock_provider, out_file, '5 records written to "demo.html"')

    assert len(pushed) == 1
    assert pushed[0].output_message.message_type == OutputMessageTypes.OMT_FileOutput
    assert pushed[0].output_message.message == f'{out_file}|5 records written to "demo.html"'
