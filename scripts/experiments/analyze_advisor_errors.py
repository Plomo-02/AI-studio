"""Reconstruct archived adviser errors without inference, tools or workspace mutation."""

import argparse
import json
from pathlib import Path

from raglab.advisor.error_analysis import analyze, read_json
from raglab.models import digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("documentazione/valutazioni/macos-dev-v3"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = analyze(args.source)
    findings_path = Path("data/advisor-error-controls-v1/review-findings.json")
    findings = read_json(findings_path)
    for finding in findings["findings"]:
        relative, pointer = finding["source"].split("#", 1)
        source_path = (args.source / relative).resolve()
        if not source_path.is_relative_to(args.source.resolve()):
            raise ValueError("Riferimento di una constatazione fuori dalla run")
        value = read_json(source_path)
        for token in pointer[1:].split("/"):
            value = value[int(token)] if isinstance(value, list) else value[token]
        finding["source_value_hash"] = digest(value)
    report["curated_claim_findings"] = findings
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "register.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    fixtures = []
    ledger = read_json(args.source / "provider-calls.json")["calls"]
    for attempt in report["attempts"]:
        if attempt["replay"]["status"] != "rejected":
            continue
        fixture = {
            "id": attempt["id"],
            "case": attempt["case"],
            "role": attempt["role"],
            "category": attempt["replay"]["category"],
            "source": str(args.source / "provider-calls.json") + f"#/calls/{attempt['ledger_index']}/output",
            "content": ledger[attempt["ledger_index"]]["output"],
            "expected": attempt["replay"],
        }
        fixtures.append(fixture)
    (args.output / "replay-fixtures.json").write_text(
        json.dumps(fixtures, ensure_ascii=False, indent=2) + "\n"
    )
    lines = [
        "# Registro offline degli errori del counselor",
        "",
        "Ricostruzione di chiamate reali archiviate, non una nuova valutazione LLM.",
        "Zero chiamate modello nuove. I replay controllano schema e porte; non eseguono risorse o pipeline.",
        "",
        "| Ruolo | Chiamate completate | Errori trasporto | Output/tool rifiutati | "
        "Recuperati nella fase | Non recuperati |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for role in report["roles"]:
        lines.append(
            "| {role} | {completed_provider_calls} | {transport_failures} | "
            "{observed_rejected_calls} | {recovered_rejected_calls} | "
            "{not_recovered_rejected_calls} |".format(**role)
        )
    lines += [
        "",
        "Il denominatore delle percentuali nel JSON è il numero di risposte completate dello stesso ruolo.",
        "Gli errori di autenticazione non sono errori di ragionamento dell’analista.",
        "La tabella non rileva automaticamente le obiezioni o approvazioni "
        "semanticamente errate dei revisori.",
        "",
        f"Fixture storiche rifiutate dai validatori attuali: {len(fixtures)}.",
        f"Eventi non associati con certezza: {len(report['unmatched_events'])}.",
        f"Subtotale storico riportato: {report['known_cost_subtotal_usd']:.8f} USD; "
        f"costi sconosciuti: {report['unknown_cost_calls']}.",
        "",
        "## Esito dei lavori",
        "",
    ]
    for row in report["outcomes"]:
        failure = row["build_error"] or row["last_stop"]
        detail = failure.splitlines()[0] if failure else "Consultare gli esiti delle revisioni."
        lines.append(
            f"- **{row['case']}**: stato consulenza `{row['consultation_status']}`, "
            f"proposta pronta `{row['proposal_ready']}`. {detail}"
        )
    lines += ["", "## Verifica delle affermazioni dei revisori", ""]
    for finding in findings["findings"]:
        lines.append(
            f"- **{finding['id']} · {finding['role']} · {finding['case']}**: "
            f"{finding['assessment']} Fonte: `{finding['source']}`."
        )
    lines += [
        "",
        "Queste sono verifiche di singole affermazioni. Una giustificazione falsa non "
        "dimostra da sola che l'intera decisione fosse errata.",
        "",
        "## Limiti",
        "",
        *["- " + item for item in report["limitations"]],
    ]
    (args.output / "README.md").write_text("\n".join(lines) + "\n")
    print(
        json.dumps(
            {
                "provider_attempts": len(report["attempts"]),
                "historical_replay_fixtures": len(fixtures),
                "unmatched_events": len(report["unmatched_events"]),
                "new_model_calls": 0,
            }
        )
    )


if __name__ == "__main__":
    main()
