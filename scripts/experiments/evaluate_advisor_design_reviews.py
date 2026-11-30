"""Score supplied reviews against authored controls. This script never calls a model."""

import argparse
import json
from pathlib import Path

from raglab.advisor.design import DesignReview, check_review_references
from raglab.models import digest


def evaluate(controls, reviews):
    cases = {case["id"]: case for case in controls["cases"]}
    supplied = {}
    for item in reviews:
        if item["case_id"] not in cases or item["case_id"] in supplied:
            raise ValueError("ID di controllo sconosciuto o duplicato")
        supplied[item["case_id"]] = item
    rows = []
    for identifier, case in cases.items():
        row = {"case_id": identifier, "expected": case["expected"], "status": "pending"}
        item = supplied.get(identifier)
        if item is not None:
            try:
                if item.get("design_hash") != digest(case["pipeline_design"]):
                    raise ValueError("La revisione non corrisponde alla versione del progetto")
                review = DesignReview.model_validate(item["review"])
                check_review_references(
                    review,
                    {"goal": case["brief"], "pipeline_design": case["pipeline_design"], "corpus_profile": {}},
                )
                issues = {check.criterion for check in review.checks if check.status == "issue"}
                expected = case["expected"]
                row.update(
                    status="evaluated",
                    verdict=review.verdict,
                    agrees_with_authored_expectation=review.verdict == expected["verdict"]
                    and set(expected["issue_criteria"]) <= issues,
                    false_approval=expected["verdict"] == "revise" and review.verdict == "coherent",
                    false_rejection=expected["verdict"] == "coherent" and review.verdict == "revise",
                    unresolved=review.verdict == "insufficient_information",
                    missed_expected_issue=bool(set(expected["issue_criteria"]) - issues),
                )
            except ValueError as error:
                row.update(status="invalid_review", error=str(error)[:1500])
        rows.append(row)
    judged = [row for row in rows if row["status"] == "evaluated"]
    return {
        "schema_version": 1,
        "scope": "Offline comparison to authored expectations, not a model benchmark",
        "controls_hash": controls["cases_hash"],
        "new_model_calls": 0,
        "status": "awaiting_reviews"
        if not supplied
        else "partial"
        if len(judged) != len(cases)
        else "completed",
        "controls": len(cases),
        "submitted_reviews": len(supplied),
        "valid_reviews": len(judged),
        "pending_reviews": sum(row["status"] == "pending" for row in rows),
        "invalid_reviews": sum(row["status"] == "invalid_review" for row in rows),
        "false_approvals": sum(row["false_approval"] for row in judged),
        "false_rejections": sum(row["false_rejection"] for row in judged),
        "unresolved_reviews": sum(row["unresolved"] for row in judged),
        "agreement_rate": sum(row["agrees_with_authored_expectation"] for row in judged) / len(judged)
        if judged
        else None,
        "rows": rows,
        "limitations": [
            "No semantic quality is established by schema/reference validation alone.",
            "Reviewer outputs have not been collected unless explicitly supplied.",
            "Authored expectations are not human-validated universal architecture labels.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--controls", type=Path, default=Path("data/advisor-design-controls-v1/controls.json")
    )
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    controls = json.loads(args.controls.read_text())
    reviews = json.loads(args.reviews.read_text()) if args.reviews else []
    result = evaluate(controls, reviews)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        output.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                key: result[key]
                for key in [
                    "status",
                    "controls",
                    "submitted_reviews",
                    "valid_reviews",
                    "agreement_rate",
                    "new_model_calls",
                ]
            }
        )
    )


if __name__ == "__main__":
    main()
