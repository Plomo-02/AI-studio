"""Independent aggregation: count failed answers in denominators; preserve raw model outputs."""

import html
import json
from pathlib import Path

from raglab.storage import write_json

ROOT = Path("documentazione/valutazioni")


def scores(measurement):
    rows = measurement.get("rows", [])
    grades = [
        (r.get("judgment", {}).get("grades") or {}).get("answer_correctness", {}).get("score") for r in rows
    ]
    return {
        **measurement.get("summary", {}),
        "retrieval_scored_questions": sum(r.get("recall") is not None for r in rows),
        "judged_questions": sum(r.get("judgment", {}).get("status") == "completed" for r in rows),
        "llm_scored_questions": sum(g is not None for g in grades),
        "correctness_all_attempts": sum(g or 0 for g in grades) / len(rows) if rows else None,
        "reference_checks_all_attempts": sum(r.get("expected_facts_present") is True for r in rows)
        / len(rows)
        if rows
        else None,
    }


def main():
    latest = ROOT / "consulente-sintetico-v2"
    results = {p.parent.name: json.loads(p.read_text(encoding="utf-8")) for p in latest.glob("*/result.json")}
    costs, calls = [], 0
    for folder in ROOT.glob("consulente-sintetico-v[12]"):
        value = json.loads((folder / "provider-calls.json").read_text(encoding="utf-8"))
        calls += len(value["calls"])
        costs.extend(c.get("cost") for c in value["calls"])
    assessment = {
        "date": "2026-11-07",
        "model": "qwen/qwen3.7-flash",
        "real_calls": calls,
        "reported_cost_usd": sum(costs) if all(c is not None for c in costs) else None,
        "scenarios": {},
        "notes": [
            "Two exploratory series with repairs and recovery; not independent statistical replicates.",
            "Same model family generates answers and judges them in separate calls.",
            "Failed answers count as zero in all-attempt correctness, not as missing successful cases.",
        ],
    }
    verdicts = {
        "create": (
            "Promossa per semplicità",
            "Recupero alla pari con la baseline: non dimostra un miglioramento. "
            "Nell'ultima prova completa, 8/8 risposte valide contro 7/8 della baseline; "
            "la differenza è un singolo errore di formato e non prova superiorità generale.",
        ),
        "improve": (
            "Bocciata nella prova",
            "L'assemblatore non produce un grafo valido entro quattro tentativi. "
            "Propone GraphRAG senza riuscire a completare il confronto con il miglioramento BM25. "
            "Nessun beneficio misurato attribuibile alla proposta.",
        ),
        "memory": (
            "Promossa solo in parte",
            "Memoria corretta nei quattro turni verificati. "
            "Una domanda senza risposta e la calcolatrice vengono rifiutate. "
            "Il vincolo globale di citazioni del corpus confligge con il calcolo puro. "
            "La risposta richiede circa tre volte il tempo della baseline, senza migliorare "
            "le risposte fattuali misurate.",
        ),
    }
    table_rows, cards = [], []
    labels = {"create": "Creazione", "improve": "Miglioramento / GraphRAG", "memory": "Memoria e strumenti"}
    for name in ("create", "improve", "memory"):
        result = results[name]
        baseline, proposed = (
            scores(result.get("answers_baseline", {})),
            scores(result.get("answers_selected", {})),
        )
        conversations = result.get("conversations", [])
        calculator = result.get("calculator", {})
        row = {
            "status": result["status"],
            "verdict": verdicts[name][0],
            "explanation": verdicts[name][1],
            "baseline": baseline,
            "proposed": proposed,
            "conversation_passed": sum(t["passed"] for t in conversations),
            "conversation_turns": len(conversations),
            "calculator_status": calculator.get("status"),
            "calculator_error": calculator.get("error"),
            "audit": result.get("audit"),
            "built": bool(result.get("built")),
            "failure": result.get("error") or result.get("build_error"),
        }
        assessment["scenarios"][name] = row

        def fraction(s):
            return (
                f"{s.get('completed', 0)}/{s.get('questions', 0)}" if s.get("questions") else "Non eseguibile"
            )

        table_rows.append(
            f"<tr><th>{labels[name]}</th>"
            f"<td>{fraction(baseline) if baseline.get('questions') else 'Non misurata'}</td>"
            f"<td>{fraction(proposed)}</td>"
            f"<td>{html.escape(row['verdict'])}</td></tr>"
        )
        graph_path = next(iter(result.get("built", {})), None)
        graph_link = (
            f'<a href="{name}/graph-{html.escape(graph_path)}.json">Grafo costruito</a>' if graph_path else ""
        )
        failures = [r for r in result.get("answers_selected", {}).get("rows", []) if r.get("error")]
        details = "".join(f"<li>{html.escape(r['id'])}: {html.escape(r['error'])}</li>" for r in failures)
        if calculator.get("error"):
            details += f"<li>Calcolatrice: {html.escape(calculator['error'])}</li>"
        cards.append(
            f'<article><span class="label">{labels[name].upper()}</span>'
            f'<h2>{html.escape(row["verdict"])}</h2>'
            f"<p>{html.escape(row['explanation'])}</p><ul>{details}</ul><p>{graph_link} · "
            f'<a href="{name}/result.json">Misure</a> · <a href="{name}/consultation.json">Consulenza</a> · '
            f'<a href="{name}/model-proposals.json">Proposte originali</a></p></article>'
        )
    write_json(latest / "assessment.json", assessment)
    page = (Path(__file__).parent / "templates" / "advisor_evaluation.html").read_text(encoding="utf-8")
    page = (
        page.replace("__TABLE_ROWS__", "".join(table_rows))
        .replace("__CARDS__", "".join(cards))
        .replace("__CALLS__", str(calls))
        .replace("__COST__", f"{assessment['reported_cost_usd']:.8f}")
    )
    (latest / "rapporto.html").write_text(page, encoding="utf-8")
    print(
        json.dumps(
            {
                "calls": calls,
                "reported_cost_usd": assessment["reported_cost_usd"],
                "report": str(latest / "rapporto.html"),
            }
        )
    )


if __name__ == "__main__":
    main()
