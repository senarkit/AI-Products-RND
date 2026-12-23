import json

from ai_scoring_evals.agents import LeadOrchestrator
from ai_scoring_evals.cli import main
from ai_scoring_evals.dataset import load_raw_records
from ai_scoring_evals.prompts import build_scoring_user_prompt
from ai_scoring_evals.rubric import DEFAULT_QA_RUBRIC


def test_lead_orchestrator_runs_all_7_agents_and_emits_trace():
    raw_records = load_raw_records()
    orch = LeadOrchestrator(backend="heuristic")
    res = orch.run(raw_records, tier="dev", repeats=2, sample_rate=0.05)

    assert res.num_input_records == 12
    assert res.num_scored_records == 12
    layers = [ev.layer for ev in res.pipeline_trace.events]
    assert layers == ["L0", "L1", "L2", "L3", "L4", "L5", "L6"]
    for ev in res.pipeline_trace.events:
        assert ev.input_hash.startswith("sha256:")
        assert ev.output_hash.startswith("sha256:")
        assert ev.summary

    payload = res.to_dict(include_dialogs=True)
    json.dumps(payload)  # Must serialize cleanly.
    assert payload["evaluation_stats"]["overall_mae_ci"]["ci_low"] <= payload["score_eval"]["overall"]["mae"]
    assert payload["diagnostics"]["stratified_sample"]["sample_size"] >= 1
    assert payload["governance"]["verdict"] in {"ALLOW", "WARN_ESCALATE", "BLOCK"}
    assert len(payload["records"]) == 12
    assert "dialogue" in payload["records"][0]


def test_schema_boundary_contract_quarantines_passthrough_fields():
    raw_records = load_raw_records()
    # Inject a unique sentinel extra field alongside `resolved`.
    sentinel = "AQM_SENTINEL_DO_NOT_LEAK_99123"
    mutated = []
    for rec in raw_records:
        copy = dict(rec)
        copy["internal_sentinel_extra"] = sentinel
        mutated.append(copy)

    res = LeadOrchestrator(backend="heuristic").run(mutated, tier="dev")

    # Passthrough keys must stay strictly quarantined outside scoring inputs & prompts.
    for env in res.envelopes:
        assert env.passthrough_metadata["internal_sentinel_extra"] == sentinel
        assert "resolved" in env.passthrough_metadata
        assert "resolved" not in env.dialog.metadata
        assert "internal_sentinel_extra" not in env.dialog.metadata
        prompt = build_scoring_user_prompt(env.dialog, DEFAULT_QA_RUBRIC, research_context="test ctx")
        assert sentinel not in prompt

    for dossier in res.dossiers:
        d_json = json.dumps(dossier.to_dict())
        assert sentinel not in d_json
        assert '"resolved"' not in d_json

    for decision in res.decisions:
        dec_json = json.dumps(decision.to_dict())
        assert sentinel not in dec_json

    # Human QA stratified sample DOES preserve passthrough metadata for reviewers.
    assert res.diagnostics is not None
    for item in res.diagnostics.stratified_sample.items:
        assert item.passthrough_metadata["internal_sentinel_extra"] == sentinel
        assert "resolved" in item.passthrough_metadata


def test_cli_pipeline_and_eval_include_dialogs(tmp_path, capsys):
    out_pipe = tmp_path / "pipe.json"
    rc = main(["pipeline", "--tier", "dev", "--format", "json", "--output", str(out_pipe)])
    assert rc == 0
    pipe_data = json.loads(out_pipe.read_text(encoding="utf-8"))
    assert len(pipe_data["pipeline_trace"]["events"]) == 7

    # STAGING blocks due to low n=12 and strict recall rules.
    rc_stage = main(["pipeline", "--tier", "staging", "--fail-on-gates"])
    assert rc_stage == 1
    out_txt = capsys.readouterr().out
    assert "PIPELINE TRACE" in out_txt

    out_eval = tmp_path / "eval_with_dialogs.json"
    rc_eval = main(["eval", "--format", "json", "--include-dialogs", "--output", str(out_eval)])
    assert rc_eval == 0
    eval_data = json.loads(out_eval.read_text(encoding="utf-8"))
    assert "dialogs" in eval_data
    assert "cs_001" in eval_data["dialogs"]
