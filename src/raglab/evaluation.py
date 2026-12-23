from __future__ import annotations

import csv
import json
import math
import statistics
from pathlib import Path

from raglab.chunking import TokenCounter
from raglab.i18n import tr
from raglab.models import Hit, IndexSnapshot, Question, RetrievalConfig, SourceRange, digest
from raglab.retrieval import BM25
from raglab.storage import write_json


def covered_fraction(evidence: SourceRange, retrieved: list[SourceRange]) -> float:
    intervals = sorted(
        (max(evidence.start, r.start), min(evidence.end, r.end))
        for r in retrieved
        if r.document_id == evidence.document_id and r.start < evidence.end and r.end > evidence.start
    )
    covered, end = 0, evidence.start
    for start, stop in intervals:
        covered += max(0, stop - max(start, end))
        end = max(end, stop)
    return covered / (evidence.end - evidence.start)


def evidence_metrics(question: Question, hits: list[Hit]) -> dict:
    if not question.answerable:
        return {"evidence_recall_at_5": None, "complete_evidence": None}
    retrieved = [h.chunk.source for h in hits[:5]]
    fractions = [
        [covered_fraction(e, retrieved) for e in sufficient] for sufficient in question.evidence_sets
    ]
    recalls = [sum(f >= 0.8 for f in group) / len(group) for group in fractions]
    return {
        "evidence_recall_at_5": max(recalls),
        "complete_evidence": any(r == 1 for r in recalls),
        "evidence_coverage_fractions": fractions,
    }


def load_questions(path: Path, index: IndexSnapshot) -> list[Question]:
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = [Question.model_validate(q) for q in data["questions"]]
    if len({q.id for q in questions}) != len(questions):
        raise ValueError(tr("ID domande duplicati", "Duplicate question IDs"))
    documents = {d.id: d for d in index.documents}
    for question in questions:
        for group in question.evidence_sets:
            for evidence in group:
                document = documents.get(evidence.document_id)
                if document is None or evidence.end > len(document.text):
                    raise ValueError(
                        tr(
                            f"Evidenza non valida o corpus diverso: {question.id}",
                            f"Invalid evidence or different corpus: {question.id}",
                        )
                    )
    return questions


def evaluate_retrieval(
    index: IndexSnapshot,
    questions: list[Question],
    config: RetrievalConfig,
    counter: TokenCounter,
    output: Path,
    split: str = "dev",
) -> dict:
    import time

    if counter.file_hash != index.tokenizer_hash:
        raise ValueError(
            tr(
                "Tokenizer non compatibile con l'indice",
                "Tokenizer is not compatible with the index",
            )
        )
    selected = [q for q in questions if q.split == split]
    if not selected:
        raise ValueError(tr("Split vuoto", "Split is empty"))
    retriever = BM25(index.chunks)
    rows = []
    for question in selected:
        started = time.perf_counter()
        hits = retriever.search(question.question, config)
        latency = (time.perf_counter() - started) * 1000
        rows.append(
            {
                "question_id": question.id,
                "question": question.question,
                "answerable": question.answerable,
                "category": question.category,
                "language": question.language,
                **evidence_metrics(question, hits),
                "retrieved_chunk_ids": [h.chunk.id for h in hits],
                "retrieval_ms": latency,
            }
        )
    scored = [r for r in rows if r["evidence_recall_at_5"] is not None]
    latencies = sorted(r["retrieval_ms"] for r in rows)
    report = {
        "evaluation": "retrieval_only",
        "index_id": index.id,
        "collection_id": index.collection_id,
        "benchmark_hash": digest([q.model_dump(mode="json") for q in selected]),
        "config": config.model_dump(mode="json"),
        "split": split,
        "question_count": len(rows),
        "answerable_count": len(scored),
        "coverage_threshold": 0.8,
        "evidence_recall_at_5": statistics.mean(r["evidence_recall_at_5"] for r in scored)
        if scored
        else None,
        "complete_evidence_rate": statistics.mean(r["complete_evidence"] for r in scored) if scored else None,
        "retrieval_median_ms": statistics.median(latencies),
        "retrieval_p95_ms": latencies[max(0, math.ceil(0.95 * len(latencies)) - 1)],
        "generation_quality": None,
        "cost": None,
        "llm_calls": 0,
        "rows": rows,
    }
    write_json(output / "evaluation.json", report)
    fields = [
        "question_id",
        "question",
        "answerable",
        "category",
        "language",
        "evidence_recall_at_5",
        "complete_evidence",
        "retrieval_ms",
    ]
    with (output / "evaluation.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return {k: v for k, v in report.items() if k != "rows"}
