"""LangGraph coordinator, private specialist subgraphs and bounded evaluator/optimizer loops."""

from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from raglab.advisor.benchmarks import compare, holdout
from raglab.advisor.compiler import inspect_candidate
from raglab.advisor.design import REVIEW_CRITERIA, THEORETICAL_RULES, DesignReview, PipelineDesign
from raglab.advisor.models import EXPERTS, LABELS, Bundle, ExpertReport, GoalSpec, Plan, Review
from raglab.advisor.profiling import compact_catalog, corpus_profile, graph_assessment
from raglab.advisor.tools import catalog_for_role
from raglab.models import digest


def merge(left, right):
    return {**(left or {}), **(right or {})}


def messages(left, right):
    values = {m["id"]: m for m in [*(left or []), *(right or [])]}
    # Older checkpoints lack sequence; retain a deterministic fallback for them.
    return sorted(values.values(), key=lambda m: (m.get("round", 0), m.get("sequence", -1), m["id"]))


def delivered(left, right):
    return sorted(set(left or []) | set(right or []))


class State(TypedDict, total=False):
    pipeline_design: dict
    design_hash: str
    design_review: dict
    profile: dict
    assessment: dict
    snapshot: dict
    goal: dict
    initial_goal: dict
    plan: dict
    reports: Annotated[dict, merge]
    messages: Annotated[list, messages]
    delivered_message_ids: Annotated[list, delivered]
    round: int
    discussion: int
    phase: str
    bundle: dict
    validation: list
    critic: dict
    verifier: dict
    dev: dict
    test_verification: dict
    selected_id: str | None
    ready: bool
    explanation: str
    revision_roles: list
    constraint_issues: list
    design_revision_history: list
    design_readiness: dict
    unresolved_messages: list
    user_clarification: str
    repair_queue: list[str]


def unanswered(state):
    values = state.get("messages", [])
    answered = {
        m.get("reply_to")
        for m in values
        if m["kind"] == "answer" and m.get("answer_status", "answered") == "answered"
    }
    return [m for m in values if m["kind"] == "question" and m["id"] not in answered]


def pending_messages(state):
    seen = set(state.get("delivered_message_ids", []))
    return [
        m
        for m in state.get("messages", [])
        if m["id"] not in seen
        and m.get("round", 0) == state.get("round", 0)
        and m.get("profile_hash") == state.get("profile", {}).get("hash")
    ]


def role_inbox(role, state, *, require_answers=False):
    inbox = [m for m in messages([], pending_messages(state)) if m["to"] == role][-12:]
    if require_answers:
        # Every question needs a reply, and ExpertReport allows at most six messages.
        question_ids = [m["id"] for m in inbox if m["kind"] == "question"]
        selected = set(question_ids[:6])
        inbox = [m for m in inbox if m["kind"] != "question" or m["id"] in selected]
    return inbox


def report_view(report):
    if not report:
        return None
    return {
        k: report[k] for k in ("role", "profile_hash", "chunking_report_hash", "hash", "round") if k in report
    } | {"report": report["report"]}


def role_payload(context, role, state, task=""):
    from raglab.generation import grounded_generation_contract

    profile = state.get("profile", {})
    observations = {k: v for k, v in profile.items() if k not in {"samples", "documents"}}
    observations["document_overview"] = [
        {
            k: d[k]
            for k in (
                "id",
                "name",
                "format",
                "characters",
                "paragraphs",
                "heading_counts",
                "code_fences",
                "technical_identifiers",
                "images_markdown",
            )
        }
        for d in profile.get("documents", [])[:12]
    ]
    observations["overview_truncated"] = len(profile.get("documents", [])) > 12
    common = {
        "runtime_behaviours": {"generate": grounded_generation_contract()},
        "goal": state.get("goal"),
        "task": task,
        "round": state.get("round", 0),
        "brief": {
            "requested_goal": context.body.goal,
            "mode": context.body.mode,
            "constraints": context.body.constraints,
            "evaluate": context.body.evaluate,
            "prepare_resources": context.body.prepare_resources,
            "max_candidates": context.body.max_candidates,
            "objective": context.body.objective,
            "latency_limit_ms": context.body.latency_limit_ms,
            "query_cost_limit_usd": context.body.query_cost_limit_usd,
            "minimum_improvement": context.body.minimum_improvement,
        },
    }
    if state.get("design_review"):
        common["design_revision_feedback"] = {
            "review": state["design_review"],
            "assigned_findings": [
                f for f in state["design_review"].get("findings", []) if f["specialist"] == role
            ],
            "instruction": "Rispondi ai problemi assegnati con correzione o dissenso motivato; "
            "non modificare i requisiti originali.",
        }
        common["previous_domain_report"] = report_view(state.get("reports", {}).get(role))
        assigned = common["design_revision_feedback"]["assigned_findings"]
        common["design_revision_feedback"]["activation_reason"] = (
            "Correggi i problemi assegnati nel tuo dominio."
            if assigned
            else "Verifica il tuo report precedente dopo un aggiornamento delle dipendenze. "
            "Se la decisione resta valida, confermala; non copiare configurazioni di altri domini."
        )
    if state.get("round", 0):
        common["revision_feedback"] = {
            "validation": state.get("validation"),
            "dev_measurements": state.get("dev"),
        }
        if role != "verifier":
            common["revision_feedback"].update(critic=state.get("critic"), verifier=state.get("verifier"))
    if role in {"documents", "chunking", "graph_rag", "classic_rag"}:
        common["corpus_profile"] = observations
        common["sample"] = [{**s, "text": s["text"][:500]} for s in profile.get("samples", [])[:8]]
    else:
        common["corpus_summary"] = {
            "documents": len(context.index.documents),
            "chunks": len(context.index.chunks),
            "profile_hash": profile.get("hash"),
        }
    if role in {"graph_rag", "classic_rag"}:
        report = state.get("reports", {}).get("chunking")
        if not report or report["profile_hash"] != profile["hash"]:
            raise ValueError("Il report chunking deve precedere entrambi gli esperti RAG")
        # Both RAG experts receive precisely the same versioned report, including alternative configurations.
        common["chunking_report"] = report_view(report)
    elif role == "chunking":
        common["documents_report"] = report_view(state.get("reports", {}).get("documents"))
    common["inbox"] = role_inbox(role, state, require_answers=context.body.mode == "design")
    if context.body.mode == "design" and common["inbox"]:
        previous = state.get("reports", {}).get(role)
        if previous and previous["profile_hash"] == profile.get("hash"):
            common.setdefault("previous_domain_report", report_view(previous))
    if role not in {"analyst", "documents", "chunking"}:
        common["peer_summaries"] = {
            key: value["report"]["summary"] for key, value in state.get("reports", {}).items() if key != role
        }
    if role in {"assembler", "critic", "verifier", "coordinator", "architecture", "memory", "prompt"}:
        common["current_graph"] = context.baseline.model_dump(mode="json")
        common["runtime_rules"] = state.get("assessment", {}).get("runtime_rules", [])
    catalog = catalog_for_role(role)
    if catalog:
        common["node_catalog"] = catalog
    if role in {"assembler", "rag_supervisor"}:
        common["expert_reports"] = {
            key: report_view(value) for key, value in state.get("reports", {}).items()
        }
    if context.body.mode == "design":
        common.pop("current_graph", None)
        common["method_rules"] = THEORETICAL_RULES
        common["consultation_scope"] = (
            "Consulenza teorica in sola lettura. Nessun pilot, benchmark o preparazione. "
            "Restituisci parametri espliciti del tuo dominio e chiedi riscontri tramite messages. "
            "Le raccomandazioni locali di produzione restano non eseguibili oggi."
        )
        common["specialist_directory"] = {r: LABELS[r] for r in EXPERTS if r != role}
    if role in {"critic", "verifier"}:
        common.update(
            bundle=state.get("bundle"),
            structural_validation=state.get("validation"),
            dev_measurements=state.get("dev"),
        )
    if role == "assembler":
        common["feedback"] = {
            "critic": state.get("critic"),
            "verifier": state.get("verifier"),
            "validation": state.get("validation"),
            "dev": state.get("dev"),
        }
        # Supply complete contracts and valid topology examples directly. The
        # assembler's bounded turns need not be spent discovering basic ports.
        from raglab.graph_studio import node_catalog, template_graph

        common["construction_contracts"] = [
            {key: node[key] for key in ("type", "schema", "inputs", "outputs", "optional_inputs")}
            for node in node_catalog()
            if node["type"]
            in {
                "graph_agent",
                "graph_retrieve",
                "index_ref",
                "evidence_merge",
                "agent",
                "generate",
                "context",
            }
        ]
        common["validated_templates"] = {
            name: template_graph(context.index.chunk_config, name).model_dump(mode="json")
            for name in ("baseline", "graphrag", "agent_graphrag")
        }
        common["construction_rules"] = [
            "I template sono esempi di topologie valide, non prove che GraphRAG sia utile.",
            "graph_agent sceglie fra allowed_seed_modes/allowed_traversals; "
            "seed_mode e traversal sono parametri di graph_retrieve.",
            "max_candidates del pianificatore deve essere almeno max_top_k.",
            "Il binding base e valido solo per index_ref, non per graph_retrieve.",
            "Un knowledge graph esistente si seleziona con knowledge_graph_id e "
            "un indice compatibile. Non inventare ID o riferimenti simbolici.",
            "Per confrontare GraphRAG proponi anche un candidato BM25 valido e ben configurato.",
            "agent non ha ingresso context: collega retrieve.evidence alla porta agent.evidence. "
            "context.context e invece collegabile a generate.context. Non cambiare solo il tipo "
            "di generate in agent lasciando invariati gli archi.",
        ]
    if role == "coordinator":
        common["experts"] = {r: LABELS[r] for r in EXPERTS}
        common["feedback"] = {"critic": state.get("critic"), "verifier": state.get("verifier")}
    # Designers only ever see dev examples. Holdout content is deliberately not projected here.
    if context.body.dataset_id and role not in {"analyst", "coordinator"}:
        from raglab.datasets import load

        dataset = load(context.store, context.body.dataset_id)
        common["dev_examples"] = [
            {k: q[k] for k in ("id", "question", "expected_answer", "answerable")}
            for q in dataset["questions"]
            if q["split"] == "dev"
        ][:6]
        common["test_count"] = sum(q["split"] == "test" for q in dataset["questions"])
    return common


def pack_report(context, role, value, state, phase):
    report = {
        "role": role,
        "report": value,
        "profile_hash": state["profile"]["hash"],
        "round": state.get("round", 0),
        "phase": phase,
    }
    if role in {"graph_rag", "classic_rag"}:
        report["chunking_report_hash"] = state["reports"]["chunking"]["hash"]
    report["hash"] = digest(report)
    published = [
        {
            **message,
            "id": digest([context.identifier, role, phase, i, message]),
            "from": role,
            "profile_hash": state["profile"]["hash"],
            "round": state.get("round", 0),
            "phase": phase,
        }
        for i, message in enumerate(value.get("messages", []))
    ]
    for message in published:
        message["sequence"] = context.repo.event(
            context.identifier,
            "agent_message",
            message_type=message["kind"],
            **{key: value for key, value in message.items() if key != "kind"},
        )
    context.repo.event(context.identifier, "expert_report", role=role, report_hash=report["hash"])
    return {
        "reports": {role: report},
        "messages": published,
        "delivered_message_ids": [
            m["id"] for m in role_inbox(role, state, require_answers=context.body.mode == "design")
        ],
    }


def build(context):
    def constraint_issues(state):
        measured = state.get("dev", {})
        if measured.get("status") != "completed":
            return (
                ["I vincoli sperimentali richiesti non sono verificabili senza un confronto completato"]
                if context.body.latency_limit_ms
                or context.body.query_cost_limit_usd
                or context.body.minimum_improvement > 0
                else []
            )
        issues = []
        if (context.body.latency_limit_ms or context.body.query_cost_limit_usd) and not measured.get(
            "winner_id"
        ):
            issues.append("Nessun candidato misurato rispetta i limiti di latenza e costo richiesti")
        if context.body.minimum_improvement > 0 and not measured.get("improvement_confirmed"):
            issues.append("Il miglioramento minimo richiesto rispetto alla baseline non e stato misurato")
        return issues

    def snapshot(state):
        from raglab.datasets import load

        profile = corpus_profile(context.index)
        snap = {
            "index_id": context.index.id,
            "graph_hash": context.baseline.semantic_hash(),
            "documents_hash": digest([d.model_dump(mode="json") for d in context.index.documents]),
            "catalog_hash": digest(compact_catalog()),
            "embedding_hash": context.embedding_config.semantic_hash(),
            "dataset_hash": digest(load(context.store, context.body.dataset_id))
            if context.body.dataset_id
            else None,
        }
        return {
            "profile": profile,
            "snapshot": snap,
            "assessment": graph_assessment(context.baseline, context.index, context.store),
            "round": 0,
            "discussion": 0,
            "reports": {},
            "messages": [],
            "phase": "analyst",
        }

    def analyst_payload(state=None):
        payload = {
            "request": context.body.goal,
            "constraints": context.body.constraints,
            "mode": context.body.mode,
            "project": {
                "documents": len(context.index.documents),
            },
        }
        if context.body.mode == "design":
            payload["method_rules"] = THEORETICAL_RULES
        else:
            payload["project"]["node_types"] = [n.type for n in context.baseline.nodes]
        if state and state.get("user_clarification"):
            payload["user_clarification"] = state["user_clarification"]
        return payload

    def analyst(state):
        payload = analyst_payload()
        value = context.run_role("analyst", GoalSpec, payload, state, "brief")
        return {"goal": value, "initial_goal": value, "phase": "brief"}

    def clarify(state):
        answer = interrupt({"questions": state["goal"]["clarification_questions"]})
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 10000:
            raise ValueError("Inserisci un chiarimento valido")
        clarification = "\n".join(filter(None, [state.get("user_clarification"), answer]))
        value = context.run_role(
            "analyst",
            GoalSpec,
            {**analyst_payload(state), "previous": state["goal"], "user_clarification": clarification},
            state,
            "clarification-" + digest(answer)[:12],
        )
        return {"goal": value, "user_clarification": clarification}

    def coordinate(state):
        plan = context.run_role(
            "coordinator", Plan, role_payload(context, "coordinator", state), state, f"plan-{state['round']}"
        )
        tasks = {a["role"]: a for a in plan["assignments"]}
        required = (
            state.get("revision_roles")
            if state["round"]
            else ["documents", "chunking", "graph_rag", "classic_rag"]
        )
        if state["round"]:
            tasks = {role: value for role, value in tasks.items() if role in required}
        for role in required:
            tasks.setdefault(
                role, {"role": role, "task": "Valuta il tuo dominio per gli obiettivi del progetto"}
            )
        if not state["round"] and state["goal"]["needs_memory"]:
            tasks.setdefault("memory", {"role": "memory", "task": "Confronta memoria e scenari su piu turni"})
        if not state["round"] and state["goal"]["needs_tools"]:
            tasks.setdefault(
                "tools", {"role": "tools", "task": "Valuta le definizioni e i permessi dei tool"}
            )
            tasks.setdefault(
                "architecture", {"role": "architecture", "task": "Valuta l'agente per usare i tool"}
            )
        return {"plan": {**plan, "assignments": list(tasks.values())}, "phase": "documents", "discussion": 0}

    def design_consult(state):
        roles = ["documents", "chunking", "graph_rag", "classic_rag", "context", "prompt", "query"]
        if state["goal"]["needs_memory"]:
            roles.append("memory")
        if state["goal"]["needs_tools"]:
            roles.append("tools")
        return {
            "plan": {
                "summary": "Riscontro tecnico al brief prima del progetto teorico",
                "assignments": [
                    {"role": role, "task": "Valuta il brief nel tuo dominio senza eseguire prove"}
                    for role in roles
                ],
            },
            "phase": "documents",
            "discussion": 0,
        }

    def consolidate_design(state):
        value = context.run_role(
            "analyst",
            GoalSpec,
            {
                **analyst_payload(state),
                "initial_goal": state["goal"],
                "technical_reports": {k: report_view(v) for k, v in state["reports"].items()},
                "specialist_messages": state["messages"],
                "instruction": "Consolida il brief con i riscontri tecnici. Non trasformare raccomandazioni "
                "in requisiti originali. Conserva richiesta e vincoli dell'utente.",
            },
            state,
            "technical-brief",
        )
        return {"goal": value, "phase": "design"}

    def coordinate_route(state):
        assigned = {a["role"] for a in state["plan"]["assignments"]}
        if "documents" in assigned:
            return "documents"
        if "chunking" in assigned:
            return "chunking"
        return dispatch(state) if assigned else "assemble"

    def domain(role, state, phase):
        task = next((a["task"] for a in state["plan"]["assignments"] if a["role"] == role), "")
        value = context.run_role(role, ExpertReport, role_payload(context, role, state, task), state, phase)
        return pack_report(context, role, value, state, phase)

    def documents(state):
        return domain("documents", state, f"documents-{state['round']}") | {"phase": "chunking"}

    def chunking(state):
        return domain("chunking", state, f"chunking-{state['round']}") | {"phase": "analysis"}

    def dispatch(state):
        return [
            Send(
                "expert",
                {
                    "role": a["role"],
                    "state": state,
                    "phase": f"analysis-{state['round']}-{state['discussion']}",
                },
            )
            for a in state["plan"]["assignments"]
            if a["role"] not in {"documents", "chunking"}
        ]

    def expert(incoming):
        return domain(incoming["role"], incoming["state"], incoming["phase"])

    def discussion(state):
        discussion_round = state["discussion"] + 1
        tasks = {}
        if discussion_round <= context.body.discussion_rounds:
            recipients = {
                m["to"]
                for m in pending_messages(state)
                if m["round"] == state["round"]
                and m["profile_hash"] == state["profile"]["hash"]
                and m["to"] in EXPERTS
            }
            if "documents" in recipients:
                recipients.add("chunking")
            if "chunking" in recipients:
                recipients.update({"graph_rag", "classic_rag", "context"})
            for role in sorted(recipients):
                inbox = role_inbox(role, state, require_answers=context.body.mode == "design")
                task = "Aggiorna il report tecnico tenendo conto dei contributi dei colleghi."
                if any(m["kind"] == "question" for m in inbox):
                    task += " Rispondi alle domande ricevute."
                if any(m["kind"] == "answer" for m in inbox):
                    task += " Usa le risposte ricevute come contributi al report."
                tasks[role] = {"role": role, "task": task}
        return {
            "discussion": discussion_round,
            "phase": "discussion",
            "plan": {**state["plan"], "assignments": list(tasks.values())},
        }

    def debate_route(state):
        if state["discussion"] <= context.body.discussion_rounds:
            if not state["plan"]["assignments"]:
                return "rag_supervisor"
            if any(m["to"] == "documents" for m in pending_messages(state)):
                return "documents"
            # Re-open chunking only when a peer explicitly asks; downstream RAG reports then use its new hash.
            if any(m["to"] == "chunking" for m in pending_messages(state)):
                return "chunking"
            return dispatch(state)
        return "rag_supervisor"

    def supervise(state):
        value = context.run_role(
            "rag_supervisor",
            ExpertReport,
            role_payload(context, "rag_supervisor", state),
            state,
            f"rag-{state['round']}",
        )
        return pack_report(context, "rag_supervisor", value, state, f"rag-{state['round']}")

    def assemble(state):
        bundle = context.run_role(
            "assembler",
            Bundle,
            role_payload(context, "assembler", state),
            state,
            f"assemble-{state['round']}",
        )
        if len(bundle["candidates"]) > context.body.max_candidates:
            raise ValueError("Numero di candidati oltre il limite richiesto")
        return {"bundle": bundle, "phase": "validation"}

    def validate(state):
        results = []
        for candidate in state["bundle"]["candidates"]:
            try:
                result = inspect_candidate(candidate, context.index, context.store)
            except ValueError as error:
                result = {"structural": False, "error": str(error)[:2000]}
            results.append({"id": candidate["id"], **result})
        return {"validation": results}

    def critique(state):
        result = context.run_role(
            "critic", Review, role_payload(context, "critic", state), state, f"critic-{state['round']}"
        )
        return {"critic": result, "phase": "experiments"}

    def benchmark(state):
        valid = {v["id"] for v in state["validation"] if v["structural"] and not v.get("capability_gaps")}
        with context.activated():
            result = compare(context, [c for c in state["bundle"]["candidates"] if c["id"] in valid])
        return {"dev": result, "phase": "verification"}

    def verify(state):
        result = context.run_role(
            "verifier", Review, role_payload(context, "verifier", state), state, f"verify-{state['round']}"
        )
        return {"verifier": result}

    def revise_route(state):
        valid = any(v["structural"] and not v.get("capability_gaps") for v in state["validation"])
        if (
            valid
            and state["critic"]["accepted"]
            and state["verifier"]["accepted"]
            and not constraint_issues(state)
        ):
            return "finalize"
        return "revise" if state["round"] + 1 < context.body.max_rounds else "finalize"

    def revise(state):
        affected = {
            role
            for review in (state["critic"], state["verifier"])
            for role in review.get("revise_roles", [])
            if role in EXPERTS
        }
        if constraint_issues(state):
            affected.update({"classic_rag", "context"})
        if "documents" in affected:
            affected.add("chunking")
        if "chunking" in affected:
            affected.update({"graph_rag", "classic_rag", "context"})
        if "memory" in affected:
            affected.update({"query", "context"})
        return {
            "round": state["round"] + 1,
            "discussion": 0,
            "phase": "revision",
            "revision_roles": sorted(affected),
        }

    def finalize(state):
        valid = [v["id"] for v in state["validation"] if v["structural"] and not v.get("capability_gaps")]
        issues = constraint_issues(state)
        accepted = bool(
            valid and state["critic"]["accepted"] and state["verifier"]["accepted"] and not issues
        )
        winner = state.get("dev", {}).get("winner_id")
        selected = winner if winner in valid else valid[0] if valid else None
        result = {"status": "not_requested"}
        if accepted and winner:
            with context.activated():
                result = holdout(context, next(c for c in state["bundle"]["candidates"] if c["id"] == winner))
        return {
            "ready": accepted,
            "selected_id": selected,
            "test_verification": result,
            "phase": "finished",
            "constraint_issues": issues,
        }

    def explain(state):
        return {
            "ready": False,
            "phase": "finished",
            "explanation": state["reports"]["rag_supervisor"]["report"]["summary"],
        }

    def design(state):
        from raglab.generation import grounded_generation_contract

        payload = {
            "runtime_behaviours": {"generate": grounded_generation_contract()},
            "goal": state["goal"],
            "original_request": context.body.goal,
            "method_rules": THEORETICAL_RULES,
            "constraints": context.body.constraints,
            "targets_to_verify": {
                "latency_limit_ms": context.body.latency_limit_ms,
                "query_cost_limit_usd": context.body.query_cost_limit_usd,
                "minimum_improvement": context.body.minimum_improvement,
            },
            "corpus_profile": state["profile"],
            "initial_goal": state["initial_goal"],
            "expert_reports": {k: report_view(v) for k, v in state["reports"].items()},
            "specialist_messages": state["messages"],
            "scope": "Progetto teorico end-to-end, dall'ingestion alla valutazione. "
            "Scegli la soluzione piu semplice sufficiente per l'obiettivo; non tutte le funzionalita. "
            "Gli input/output sono concetti, non porte del Flowgraph. "
            "Separa ingestion e percorso delle domande con dipendenze esplicite. "
            "Descrivi loop agentici dentro un componente, senza cicli nelle dipendenze. "
            "Disponibilita nel prodotto da verificare separatamente in implementation_notes. "
            "Se tutti i componenti sono rappresentabili, flowgraph_recipe sceglie template "
            "baseline/graphrag/agent_graphrag, schema_version=2 e ID delle specifiche degli specialisti, "
            "senza riscrivere i parametri. index_selection obbligatoria: mode=reuse oppure rebuild "
            "con chunking_candidate/parsing_candidate ordinali da zero nei report. "
            "query_spec seleziona una query_candidates multi_query, oppure null se non serve. "
            "components include solo i componenti della pipeline primaria rappresentati dal template; "
            "alternative future o non selezionate vanno in alternatives/open_questions, mai in components. "
            "component_mapping copre ogni componente esattamente una volta, con ID esatti e senza extra: "
            "base_index riusa parsing/chunking, "
            "index_build prepara il nuovo indice, multi_query esegue la trasformazione scelta "
            "(query e solo ingresso e non e un mapping valido). knowledge_build costruisce il KG "
            "sull'indice selezionato; evaluation "
            "resta un piano esterno alla query. I template iniziali non rappresentano agenti "
            "generici, tool, memoria, rewrite o postprocessori: in tali casi ricetta=null e "
            "limite esplicito, mai omissioni. context e generation richiedono componenti distinti.",
        }
        payload["revision_feedback"] = state.get("design_review")
        payload["unresolved_messages"] = unanswered(state)
        value = context.run_role("architecture", PipelineDesign, payload, state, "pipeline-design")
        return {"pipeline_design": value, "design_hash": digest(value), "phase": "design_review"}

    def review_design(state):
        from raglab.advisor.design import verified_design_facts

        value = context.run_role(
            "critic",
            DesignReview,
            {
                "goal": state["goal"],
                "original_request": context.body.goal,
                "method_rules": THEORETICAL_RULES,
                "constraints": context.body.constraints,
                "corpus_profile": state["profile"],
                "targets_to_verify": {
                    "latency_limit_ms": context.body.latency_limit_ms,
                    "query_cost_limit_usd": context.body.query_cost_limit_usd,
                    "minimum_improvement": context.body.minimum_improvement,
                },
                "pipeline_design": state["pipeline_design"],
                "specialist_reports": {k: report_view(v) for k, v in state["reports"].items()},
                "criteria": REVIEW_CRITERIA,
                "previous_review": state.get("design_review"),
                "revision_history": state.get("design_revision_history", []),
                "unresolved_messages": unanswered(state),
                "verified_facts": verified_design_facts(state["pipeline_design"]),
                "scope": "Valuta solo coerenza teorica: copertura dei requisiti, percorso completo, "
                "citazioni/calcolo/astensione, complessita giustificata, piano di confronto, ipotesi. "
                "Non richiedere metriche gia misurate o porte del Flowgraph in questa fase. "
                "Ogni check deve spiegare evidenza o limite; nessuna prestazione e stata validata.",
            },
            state,
            "pipeline-design-review",
        )
        return {
            "design_review": value,
            "phase": "design_repair"
            if value["verdict"] != "coherent" and state.get("round", 0) + 1 < context.body.max_rounds
            else "finished",
            "ready": False,
            "selected_id": None,
            "test_verification": {"status": "not_requested"},
            "unresolved_messages": unanswered(state),
            "design_readiness": {
                "theoretical_verdict": value["verdict"],
                "compilation_status": "recipe_present_unverified"
                if state["pipeline_design"].get("flowgraph_recipe")
                else "no_recipe",
                "quality_measured": False,
                "revision_exhausted": value["verdict"] != "coherent"
                and state.get("round", 0) + 1 >= context.body.max_rounds,
            },
        }

    def repair_design(state):
        findings = state["design_review"].get("findings", [])
        affected = {f["specialist"] for f in findings} - {"architecture"}
        if "documents" in affected:
            affected.add("chunking")
        if "chunking" in affected:
            affected.update({"graph_rag", "classic_rag", "context"})
        history = [
            *state.get("design_revision_history", []),
            {
                "round": state.get("round", 0),
                "review": state["design_review"],
                "design_hash": state["design_hash"],
                "specialists": sorted(affected),
            },
        ]
        return {
            "round": state.get("round", 0) + 1,
            "design_revision_history": history,
            "phase": "design_repair",
            "repair_queue": sorted(affected, key=lambda r: (r != "documents", r != "chunking", r)),
        }

    def repair_specialist(state):
        role = state["repair_queue"][0]
        update = domain(role, state, f"design-repair-{state['round']}-{role}")
        remaining = state["repair_queue"][1:]
        return {**update, "repair_queue": remaining, "phase": "design_repair" if remaining else "design"}

    def repair_route(state):
        return "repair_specialist" if state.get("repair_queue") else "design"

    graph = StateGraph(State)
    for name, function in {
        "snapshot": snapshot,
        "analyst": analyst,
        "clarify": clarify,
        "coordinate": coordinate,
        "design_consult": design_consult,
        "consolidate_design": consolidate_design,
        "documents": documents,
        "chunking": chunking,
        "expert": expert,
        "discussion": discussion,
        "rag_supervisor": supervise,
        "assemble": assemble,
        "validate": validate,
        "critic": critique,
        "benchmark": benchmark,
        "verify": verify,
        "revise": revise,
        "finalize": finalize,
        "explain": explain,
        "design": design,
        "review_design": review_design,
        "repair_design": repair_design,
        "repair_specialist": repair_specialist,
    }.items():
        graph.add_node(name, function)
    graph.add_edge(START, "snapshot")
    graph.add_edge("snapshot", "analyst")
    graph.add_conditional_edges(
        "analyst",
        lambda s: (
            "clarify"
            if s["goal"]["clarification_questions"]
            else "design_consult"
            if context.body.mode == "design"
            else "coordinate"
        ),
    )
    graph.add_conditional_edges(
        "clarify",
        lambda s: (
            "clarify"
            if s["goal"]["clarification_questions"]
            else "design_consult"
            if context.body.mode == "design"
            else "coordinate"
        ),
    )
    graph.add_conditional_edges("coordinate", coordinate_route)
    graph.add_edge("design_consult", "documents")
    graph.add_edge("consolidate_design", "design")
    graph.add_edge("documents", "chunking")
    graph.add_conditional_edges("chunking", dispatch)
    graph.add_edge("expert", "discussion")
    graph.add_conditional_edges("discussion", debate_route)
    graph.add_conditional_edges(
        "rag_supervisor",
        lambda s: (
            "consolidate_design"
            if context.body.mode == "design"
            else "explain"
            if context.body.mode == "explain"
            else "assemble"
        ),
    )
    for source, target in [
        ("assemble", "validate"),
        ("validate", "critic"),
        ("critic", "benchmark"),
        ("benchmark", "verify"),
        ("revise", "coordinate"),
    ]:
        graph.add_edge(source, target)
    graph.add_conditional_edges("verify", revise_route)
    graph.add_edge("finalize", END)
    graph.add_edge("explain", END)
    graph.add_edge("design", "review_design")
    graph.add_conditional_edges(
        "review_design",
        lambda s: (
            "repair_design"
            if s["design_review"]["verdict"] != "coherent" and s.get("round", 0) + 1 < context.body.max_rounds
            else END
        ),
    )
    graph.add_conditional_edges("repair_design", repair_route)
    graph.add_conditional_edges("repair_specialist", repair_route)
    return graph
