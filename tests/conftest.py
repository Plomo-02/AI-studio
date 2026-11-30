from pathlib import Path

import pytest
from tokenizers import Tokenizer, models, pre_tokenizers

from raglab.chunking import TokenCounter
from raglab.models import ChunkConfig, RetrievalConfig
from raglab.service import ingest
from raglab.storage import Store


@pytest.fixture
def counter(tmp_path):
    # Tokenizer esplicitamente sintetico: solo test unitari offline.
    tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    path = tmp_path / "test-tokenizer.json"
    tokenizer.save(str(path))
    return TokenCounter(path)


@pytest.fixture
def lab(tmp_path, counter):
    source = tmp_path / "corpus"
    source.mkdir()
    (source / "errors.md").write_text(
        "# Errors\nRaise HTTPException to return an HTTP error.\n"
        "The status_code parameter sets the HTTP status code.\n",
        encoding="utf-8",
    )
    (source / "background.md").write_text(
        "# Background tasks\nUse BackgroundTasks to schedule small background tasks.\n"
        "Add a function with add_task after sending the response.\n",
        encoding="utf-8",
    )
    store = Store(tmp_path / "workspace")
    config = ChunkConfig(max_tokens=16, overlap=4)
    index = ingest(source, store, counter, config)
    return index, store, counter, RetrievalConfig()


@pytest.fixture
def real_tokenizer_dir():
    return Path(".cache/e5-tokenizer")


@pytest.fixture
def web_lab(lab, tmp_path, monkeypatch):
    from raglab.models import Question, SourceRange
    from raglab.storage import write_json

    index, store, counter, _ = lab
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only-api-secret")
    monkeypatch.delenv("RAG_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("RAG_LLM_ENABLE_THINKING", raising=False)
    document = next(d for d in index.documents if d.name == "errors.md")
    start = document.text.index("Raise HTTPException")
    question = Question(
        id="dev-test",
        question="How do I raise HTTPException?",
        language="en",
        split="dev",
        category="direct",
        answerable=True,
        expected_answer="Raise HTTPException.",
        evidence_sets=((SourceRange(document_id=document.id, start=start, end=start + 19),),),
    )
    questions = tmp_path / "questions.json"
    write_json(questions, {"questions": [question.model_dump(mode="json")]})
    return index, store, counter, questions, question
