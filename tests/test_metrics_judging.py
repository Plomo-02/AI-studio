import json

import pytest

from raglab.generation import LLMConfig
from raglab.judging import judge_answer
from raglab.metrics import retrieval_quality
from raglab.models import Question
from raglab.retrieval import BM25


def test_ranking_scores_use_reference_and_do_not_score_unanswerable(lab):
    index, _, _, config = lab
    hits = BM25(index.chunks).search("HTTPException", config)
    question = Question(
        id="q",
        question="HTTPException?",
        language="en",
        category="direct",
        split="dev",
        answerable=True,
        expected_answer="Raise HTTPException",
        evidence_sets=((hits[0].chunk.source,),),
    )
    scored = retrieval_quality(question, hits, index)
    assert scored["precision_at_k"] == 1
    assert scored["mrr_at_k"] == 1
    assert scored["ndcg_at_k"] == 1
    assert scored["complete_evidence"]
    assert retrieval_quality(question, [], index)["evidence_recall_at_5"] == 0
    unanswerable = question.model_copy(update={"answerable": False, "evidence_sets": ()})
    assert retrieval_quality(unanswerable, hits, index)["precision_at_k"] is None


@pytest.mark.parametrize("score", [0.9, 1.1, -1])
def test_judge_rejects_scores_outside_declared_rubric(score):
    class FakeJudge:
        config = LLMConfig(api_key="test-only-secret")

        def complete_json(self, system, user):
            result = {
                key: {"score": score, "explanation": "test only"}
                for key in ("faithfulness", "answer_relevance", "answer_correctness")
            }
            return json.dumps(result), {"usage": {"cost": 0.0001}, "cost": 0.0001}

    result = judge_answer(
        {
            "status": "completed",
            "answer": {"text": "test", "abstained": False},
            "question": "test",
            "context": "test",
        },
        generator=FakeJudge(),
    )
    assert result["status"] == "failed"
    assert result["cost"] == 0.0001
    assert result["grades"] is None
