import json
import subprocess
import sys
from pathlib import Path


def call_cli(*arguments):
    result = subprocess.run(
        [sys.executable, "-m", "raglab", *map(str, arguments)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=40,
    )
    return result, json.loads(result.stdout or result.stderr)


def test_cli_ingest_search_sources_export_and_reload(tmp_path, real_tokenizer_dir):
    source = tmp_path / "docs"
    source.mkdir()
    (source / "guide.md").write_text("# Guide\nRaise HTTPException for HTTP errors.\n", encoding="utf-8")
    prefix = ["--workspace", tmp_path / "workspace", "--tokenizer-dir", real_tokenizer_dir.resolve()]
    result, index = call_cli(*prefix, "ingest", source)
    assert result.returncode == 0
    assert index["documents"] == 1
    result, search = call_cli(*prefix, "search", "HTTPException")
    assert result.returncode == 0
    assert search["status"] == "retrieval_only"
    assert Path(search["report_html"]).is_file()
    result, excerpt = call_cli(*prefix, "source", search["run_id"], "S1")
    assert result.returncode == 0
    assert "HTTPException" in excerpt["text"]
    result, exported = call_cli("graph", "export", tmp_path / "graphs")
    assert result.returncode == 0
    result, validated = call_cli("graph", "validate", exported["exported"][1])
    assert result.returncode == 0
    assert validated["semantic_hash"]
    result, rerun = call_cli(*prefix, "search", "HTTPException", "--graph", exported["exported"][1])
    assert result.returncode == 0
    assert rerun["sources"] == search["sources"]


def test_real_corpus_manifest_benchmark_and_e5_are_consistent():
    from raglab.evaluation import load_questions
    from raglab.models import ChunkConfig
    from raglab.service import ingest, load_counter
    from raglab.storage import Store

    counter = load_counter(Path(".cache/e5-tokenizer"))
    store = Store(Path(".cache/corpus-validation"))
    index = ingest(Path("data/fastapi-pilot"), store, counter, ChunkConfig())
    questions = load_questions(Path("data/fastapi-pilot/questions.dev.json"), index)
    assert len(index.documents) == 30
    assert len(questions) == 20
    assert sum(q.answerable for q in questions) == 17


def test_serve_mounts_direct_workspace_without_account_gate(tmp_path, real_tokenizer_dir, monkeypatch):
    from fastapi.testclient import TestClient

    from raglab import cli

    captured = {}

    def fake_uvicorn_run(app, **kwargs):
        captured["app"] = app

    monkeypatch.setattr("uvicorn.run", fake_uvicorn_run)
    args = cli.parser().parse_args(
        ["--workspace", str(tmp_path / "ws"), "--tokenizer-dir", str(real_tokenizer_dir), "serve"]
    )
    assert cli.run(args) == {"status": "stopped"}

    client = TestClient(captured["app"])
    assert client.get("/api/status").status_code == 200
    assert client.get("/api/auth/status").status_code == 404
    defaults = client.get("/api/parsing-defaults")
    assert defaults.status_code == 200
    updated = {**defaults.json(), "max_calls": 42}
    assert client.post("/api/parsing-defaults", json=updated).json()["max_calls"] == 42
    assert client.get("/api/parsing-defaults").json()["max_calls"] == 42
