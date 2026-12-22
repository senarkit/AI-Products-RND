import json

from ai_scoring_evals.cli import main


def test_cli_backends_json(capsys):
    rc = main(["backends", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    names = {item["name"] for item in data}
    assert names == {"heuristic", "openai", "gemini", "ollama"}


def test_cli_score_dialog_id_json(capsys):
    rc = main(["score", "--dialog-id", "cs_001", "--backend", "heuristic", "--format", "json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["dialog_id"] == "cs_001"
    assert len(data["dimension_scores"]) == 5
    assert data["overall_score"] >= 4.0


def test_cli_eval_markdown_and_output_file(tmp_path, capsys):
    out_file = tmp_path / "report.md"
    rc = main(
        [
            "eval",
            "--backend",
            "heuristic",
            "--repeats",
            "2",
            "--format",
            "markdown",
            "--output",
            str(out_file),
        ]
    )
    assert rc == 0
    text = out_file.read_text(encoding="utf-8")
    assert "# AI Scoring & Evaluation Report" in text
    assert "## 1. Score Accuracy vs Human Labels" in text
    assert "## 2. Reason Quality Evaluation" in text
    assert "Cross-Run Stability" in text
    assert "Saved report to" in capsys.readouterr().out
