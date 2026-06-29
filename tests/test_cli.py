from pathlib import Path

from click.testing import CliRunner

from kubelog.cli import main


def _write_sample_log(path: Path) -> None:
    path.write_text(
        "\n".join(
            [
                "2026-06-12T11:00:00Z stdout F INFO starting api",
                "2026-06-12T11:00:01Z stderr F ERROR timeout while connecting",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def test_inspect_collect_and_export_workflows(tmp_path: Path) -> None:
    runner = CliRunner()
    log_path = tmp_path / "app.log"
    report_path = tmp_path / "report.html"
    _write_sample_log(log_path)

    inspect_result = runner.invoke(main, ["inspect", str(log_path), "--json-output"])
    assert inspect_result.exit_code == 0
    assert '"total": 2' in inspect_result.output
    assert '"ERROR": 1' in inspect_result.output

    collect_result = runner.invoke(
        main,
        ["collect", str(log_path), "--format", "json", "--limit", "1"],
    )
    assert collect_result.exit_code == 0
    assert '"message": "INFO starting api"' in collect_result.output

    export_result = runner.invoke(
        main,
        ["export", str(log_path), "--format", "html", "--out", str(report_path)],
    )
    assert export_result.exit_code == 0
    assert report_path.exists()
    assert report_path.stat().st_size > 0


def test_aggregate_by_level(tmp_path: Path) -> None:
    runner = CliRunner()
    log_path = tmp_path / "app.log"
    _write_sample_log(log_path)

    result = runner.invoke(main, ["aggregate", str(log_path), "--by", "level"])

    assert result.exit_code == 0
    assert "INFO" in result.output
    assert "ERROR" in result.output


def test_aggregate_and_search_json_output(tmp_path: Path) -> None:
    runner = CliRunner()
    log_path = tmp_path / "app.log"
    _write_sample_log(log_path)

    aggregate_result = runner.invoke(main, ["aggregate", str(log_path), "--by", "level", "--json-output"])
    assert aggregate_result.exit_code == 0
    assert '"by": "level"' in aggregate_result.output
    assert '"value": "ERROR"' in aggregate_result.output

    search_result = runner.invoke(main, ["search", "timeout", str(log_path), "--json-output"])
    assert search_result.exit_code == 0
    assert '"query": "timeout"' in search_result.output
    assert '"total_matches": 1' in search_result.output
