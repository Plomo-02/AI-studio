import pytest

from raglab.evaluation import covered_fraction, evidence_metrics
from raglab.models import Question, RetrievalConfig, SourceRange
from raglab.retrieval import BM25
from raglab.service import build_context


def test_retrieval_filters_and_out_of_vocabulary(lab):
    index, _, _, _ = lab
    retriever = BM25(index.chunks)
    hits = retriever.search("HTTPException status_code", RetrievalConfig())
    assert hits[0].chunk.metadata["name"] == "errors.md"
    assert retriever.search("HTTPException", RetrievalConfig(filters={"name": "background.md"})) == []
    assert retriever.search("zzzxxyy", RetrievalConfig()) == []
    assert retriever.search("", RetrievalConfig()) == []


def test_context_budget_and_duplicate_evidence(lab):
    index, _, counter, _ = lab
    hits = BM25(index.chunks).search("HTTPException", RetrievalConfig())
    context = build_context(hits * 2, index, counter, 100)
    assert len(context["citations"]) == 1
    assert any(e["reason"] == "duplicate_range" for e in context["excluded"])
    too_small = build_context(hits, index, counter, 1)
    assert not too_small["citations"]
    assert too_small["excluded"][0]["reason"] == "context_budget"


def test_interval_union_does_not_double_count_and_checks_version():
    expected = SourceRange(document_id="v1", start=100, end=200)
    found = [
        SourceRange(document_id="v1", start=90, end=150),
        SourceRange(document_id="v1", start=120, end=180),
        SourceRange(document_id="v2", start=100, end=200),
    ]
    assert covered_fraction(expected, found) == pytest.approx(0.8)
    assert covered_fraction(expected, []) == 0


def test_alternative_evidence_sets_and_unanswerable(lab):
    index, _, _, _ = lab
    hits = BM25(index.chunks).search("HTTPException", RetrievalConfig())
    question = Question(
        id="q1",
        question="HTTPException?",
        language="en",
        category="direct",
        split="dev",
        answerable=True,
        expected_answer="Raise HTTPException",
        evidence_sets=(
            (SourceRange(document_id="not-retrieved", start=0, end=10),),
            (hits[0].chunk.source,),
        ),
    )
    assert evidence_metrics(question, hits)["complete_evidence"] is True
    unanswerable = question.model_copy(update={"answerable": False, "evidence_sets": ()})
    assert evidence_metrics(unanswerable, hits)["evidence_recall_at_5"] is None
