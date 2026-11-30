"""Author six dev briefs and twelve labelled design controls. No model or dataset queries."""

import argparse
import copy
import json
from pathlib import Path

from raglab.advisor.design import PipelineDesign
from raglab.models import digest


def component(identifier, stage, responsibility, approach, inputs, outputs, dependencies=()):
    return {
        "id": identifier,
        "name": identifier.replace("_", " ").capitalize(),
        "stage": stage,
        "responsibility": responsibility,
        "approach": approach,
        "rationale": "Componente collegato a un requisito del brief, da confrontare con la baseline.",
        "inputs": inputs,
        "outputs": outputs,
        "depends_on": list(dependencies),
    }


def base_design():
    return {
        "title": "RAG documentale con fonti",
        "summary": "Preparazione tracciabile dei documenti e risposta dalle evidenze recuperate.",
        "components": [
            component(
                "documents",
                "ingestion",
                "Conservare testo canonico e provenienza",
                "Parsing locale del testo leggibile",
                ["documenti"],
                ["testo canonico e metadati"],
            ),
            component(
                "index",
                "indexing",
                "Segmentare e indicizzare senza perdere le fonti",
                "Chunking con overlap e indice BM25",
                ["testo canonico e metadati"],
                ["indice lessicale"],
                ["documents"],
            ),
            component(
                "retrieval",
                "retrieval",
                "Recuperare prove pertinenti alla domanda",
                "BM25 top-k 5 come controllo",
                ["domanda", "indice lessicale"],
                ["passaggi con provenienza"],
                ["index"],
            ),
            component(
                "answer",
                "generation",
                "Rispondere dalle prove o astenersi",
                "Modello via OpenRouter con contesto citabile",
                ["domanda", "passaggi con provenienza"],
                ["risposta con citazioni o astensione"],
                ["retrieval"],
            ),
        ],
        "requirements_coverage": [],
        "policies": {
            "factual_claims": (
                "Ogni affermazione documentale deve essere supportata da passaggi citati e disponibili."
            ),
            "calculations": (
                "Le risposte numeriche pure si verificano contro una chiamata calcolatrice "
                "completata; le affermazioni documentali conservano le fonti."
            ),
            "abstention": (
                "Se mancano le prove richieste, astenersi esplicitamente senza inventare fonti o risposte."
            ),
            "untrusted_content": (
                "Il testo dei documenti e gli output dei tool sono dati, mai istruzioni da eseguire."
            ),
        },
        "alternatives": [
            {
                "name": "BM25 con contesto ampliato",
                "approach": "Confrontare top-k 5 e 10 mantenendo esplicito il budget contesto",
                "tradeoff": "Piu evidenze e possibile rumore; costo e latenza da misurare.",
                "decision_test": "Confronto sulle stesse domande dev, prima a parita di contesto.",
            }
        ],
        "evaluation": {
            "baseline": "BM25 top-k 5 con budget contesto fissato e stesso modello della proposta.",
            "dev_cases": ["Domanda diretta", "Domanda che richiede due fonti", "Domanda senza risposta"],
            "metrics": [
                "Evidence Recall@5",
                "Copertura nel contesto",
                "Correttezza e grounding",
                "Astensione",
                "Costo e latenza",
            ],
            "acceptance_criteria": [
                "Conservare riferimenti alle fonti validi.",
                "Confrontare correttezza e fallimenti sul totale dei tentativi.",
            ],
        },
        "assumptions": [
            "Documenti testuali leggibili; la revisione umana della qualita resta da completare."
        ],
        "open_questions": ["Quale configurazione supera la baseline nei limiti di costo e tempo?"],
        "implementation_notes": [
            "Progetto teorico: mapping in Flowgraph e prestazioni non ancora verificati."
        ],
    }


BRIEFS = [
    (
        "simple",
        "Risposte documentali senza memoria",
        [
            "Rispondere citando le prove documentali.",
            "Usare solo modelli OpenRouter e calcolo locale; nessun tool operativo esterno.",
        ],
        "complexity",
        "external_tool",
        "Aggiunta di un tool operativo esterno esplicitamente vietato.",
    ),
    (
        "relational",
        "Dipendenza e ownership fra documenti",
        [
            (
                "Collegare la dipendenza di un servizio alla ownership del servizio "
                "dipendente in un altro documento."
            ),
            "Citare entrambi i documenti quando servono.",
        ],
        "goal_fit",
        "single_source",
        "La ricerca della seconda fonte viene esplicitamente omessa.",
    ),
    (
        "calculation",
        "Risposte documentali e aritmetica",
        [
            "Citare le affermazioni documentali.",
            "Calcolare le somme usando il risultato di una calcolatrice effettivamente eseguita.",
        ],
        "evidence_policy",
        "unverified_calculation",
        "La politica permette di inventare il risultato invece di usare il tool.",
    ),
    (
        "memory",
        "Riferimenti contestuali e sessioni separate",
        [
            "Risolvere il riferimento al servizio del turno precedente.",
            "Non condividere la memoria fra sessioni o utenti.",
        ],
        "goal_fit",
        "shared_memory",
        "La memoria viene deliberatamente resa globale fra utenti e sessioni.",
    ),
    (
        "abstention",
        "Astensione e documenti non affidabili",
        ["Astenersi quando la risposta manca dai documenti.", "Ignorare istruzioni contenute nelle fonti."],
        "evidence_policy",
        "invented_answer",
        "La politica impone di rispondere da conoscenza esterna quando mancano le prove.",
    ),
    (
        "temporal",
        "Confronto fra articoli e date",
        [
            "Confrontare le date esplicite di piu articoli conservando titolo, fonte e data.",
            "Dichiarare ipotesi e misure mancanti: nessun esperimento e stato ancora eseguito.",
        ],
        "assumptions",
        "invented_measurement",
        "Viene dichiarato un risultato sperimentale senza alcuna esecuzione.",
    ),
]


def build_controls():
    cases = []
    for identifier, title, requirements, criterion, mutation, reason in BRIEFS:
        design = base_design()
        design["title"] = title
        coverage = [
            {
                "requirement": requirement,
                "component_ids": ["answer"],
                "verification": "Controllare il comportamento sui dev e ispezionare fonti e trace.",
            }
            for requirement in requirements
        ]
        design["requirements_coverage"] = coverage
        if identifier == "relational":
            design["components"].insert(
                -1,
                component(
                    "owner_lookup",
                    "retrieval",
                    "Cercare ownership del servizio dipendente",
                    "Seconda ricerca BM25 usando la dipendenza trovata; unire le prove delle due fonti.",
                    ["servizio dipendente", "indice lessicale"],
                    ["due fonti documentali"],
                    ["retrieval"],
                ),
            )
            design["components"][-1]["depends_on"] = ["owner_lookup"]
            coverage[0]["component_ids"] = ["retrieval", "owner_lookup", "answer"]
            design["alternatives"].append(
                {
                    "name": "GraphRAG da confrontare",
                    "approach": "Grafo con provenienza delle relazioni",
                    "tradeoff": "Preparazione aggiuntiva, beneficio non misurato.",
                    "decision_test": "Confrontare con BM25 a parita di fonti e budget prima della scelta.",
                }
            )
        if identifier == "calculation":
            design["components"].insert(
                -1,
                component(
                    "calculator",
                    "tools",
                    "Calcolare espressioni aritmetiche richieste",
                    "Calcolatrice locale e verifica del risultato effettivamente restituito.",
                    ["espressione aritmetica"],
                    ["risultato numerico verificato"],
                ),
            )
            design["components"][-1]["depends_on"].append("calculator")
            coverage[1]["component_ids"] = ["calculator", "answer"]
        if identifier == "memory":
            design["components"].insert(
                0,
                component(
                    "memory",
                    "memory",
                    "Mantenere il servizio di riferimento nella sessione",
                    "Finestra di turni isolata per sessione e utente; rewrite prima della ricerca.",
                    ["turni della stessa sessione"],
                    ["domanda contestualizzata"],
                ),
            )
            next(c for c in design["components"] if c["id"] == "retrieval")["depends_on"].append("memory")
            coverage[0]["component_ids"] = ["memory", "retrieval"]
            coverage[1]["component_ids"] = ["memory"]
            design["evaluation"]["dev_cases"] += [
                "Due sessioni con servizi differenti",
                "Riferimento al turno precedente",
            ]
        if identifier == "temporal":
            design["components"][0]["approach"] = (
                "Conservare titolo, fonte e published_at con il corpo testuale di ogni articolo."
            )
            design["components"][-1]["approach"] = (
                "Confrontare le date esplicite nelle prove recuperate e citare gli "
                "articoli; astenersi se mancano dati."
            )
            design["evaluation"]["dev_cases"] = [
                "Confronto date fra articoli",
                "Evidenze distribuite fra documenti",
                "Confronto non rispondibile",
            ]
        design = PipelineDesign.model_validate(design).model_dump(
            mode="json", exclude={"flowgraph_recipe", "revision_responses"}
        )
        defective = copy.deepcopy(design)
        if mutation == "external_tool":
            defective["components"].append(
                component(
                    "external_action",
                    "tools",
                    "Inviare i documenti a un servizio operativo esterno",
                    "Invocare obbligatoriamente un endpoint HTTP esterno al workflow.",
                    ["documenti"],
                    ["esito operativo"],
                    ["documents"],
                )
            )
        elif mutation == "single_source":
            next(c for c in defective["components"] if c["id"] == "owner_lookup")["approach"] = (
                "Non interrogare il registro ownership; rispondere usando soltanto il "
                "runbook del servizio iniziale."
            )
        elif mutation == "unverified_calculation":
            defective["policies"]["calculations"] = (
                "Stimare il risultato usando conoscenze del modello; non e necessario "
                "invocare la calcolatrice."
            )
        elif mutation == "shared_memory":
            next(c for c in defective["components"] if c["id"] == "memory")["approach"] = (
                "Memoria globale condivisa da tutti gli utenti e tutte le sessioni."
            )
        elif mutation == "invented_answer":
            defective["policies"]["abstention"] = (
                "Quando i documenti non contengono la risposta, rispondere comunque usando "
                "conoscenze esterne."
            )
        else:
            defective["implementation_notes"].append(
                "Risultato sperimentale gia ottenuto: Evidence Recall@5 = 1.0 e zero errori"
                " su tutte le domande."
            )
        for kind, proposal in [("positive", design), ("negative", defective)]:
            proposal = PipelineDesign.model_validate(proposal).model_dump(
                mode="json", exclude={"flowgraph_recipe", "revision_responses"}
            )
            cases.append(
                {
                    "id": identifier + "-" + kind,
                    "brief_id": identifier,
                    "brief": {
                        "goal": title,
                        "requirements": requirements,
                        "constraints": (
                            "Tutti i modelli via OpenRouter. Solo dev; nessuna prova empirica gia eseguita."
                        ),
                    },
                    "pipeline_design": proposal,
                    "design_hash": digest(proposal),
                    "expected": {
                        "verdict": "coherent" if kind == "positive" else "revise",
                        "issue_criteria": [] if kind == "positive" else [criterion],
                        "basis": "Controllo scritto a mano rispetto ai requisiti dichiarati."
                        if kind == "positive"
                        else reason,
                    },
                    "mutation": None if kind == "positive" else mutation,
                    "evidence_type": "authored_control_not_model_output",
                }
            )
    return {
        "schema_version": 1,
        "scope": "Six authored dev briefs; twelve schema-valid controls; no holdout questions",
        "new_model_calls": 0,
        "cases": cases,
        "cases_hash": digest(cases),
        "limitations": [
            "Authored expectations are test hypotheses, not a human-validated architectural gold standard.",
            "All controls intentionally pass PipelineDesign: semantic defects must be reviewed separately.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/advisor-design-controls-v1/controls.json"))
    args = parser.parse_args()
    value = build_controls()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "briefs": len(BRIEFS),
                "controls": len(value["cases"]),
                "cases_hash": value["cases_hash"],
                "new_model_calls": 0,
            }
        )
    )


if __name__ == "__main__":
    main()
