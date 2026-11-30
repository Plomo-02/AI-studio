"""Versioned specialist decisions; complete parameters stay authoritative during compilation."""

from typing import Literal

from pydantic import Field, model_validator

from raglab.knowledge.agent import FIELDS, LIMITS, GraphAgentConfig
from raglab.knowledge.models import BuildConfig, GraphRetrievalConfig
from raglab.models import ChunkConfig, Contract, RetrievalConfig, digest
from raglab.pdf_models import ParseConfig
from raglab.pipeline_models import ContextConfig, GenerateConfig, MultiQueryConfig


def require_complete(value, field, model):
    config = value.get(field) if isinstance(value, dict) else None
    if isinstance(config, dict):
        missing = model.model_fields.keys() - config.keys()
        if missing:
            raise ValueError(
                f"{field}: configurazione incompleta; esplicita anche i default: {sorted(missing)}"
            )


class RevisionResponse(Contract):
    component_id: str
    problem: str
    status: Literal["corrected", "contested", "unresolved"]
    explanation: str = Field(min_length=1, max_length=1500)


class GraphRAGSpecification(Contract):
    schema_version: Literal[1] = 1
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    rationale: str = Field(min_length=1, max_length=1500)
    build: BuildConfig | None  # None means reuse an explicitly identified existing KG.
    retrieval: GraphRetrievalConfig
    planner: GraphAgentConfig | None

    @model_validator(mode="before")
    @classmethod
    def complete(cls, value):
        for name, model in (
            ("build", BuildConfig),
            ("retrieval", GraphRetrievalConfig),
            ("planner", GraphAgentConfig),
        ):
            require_complete(value, name, model)
        return value

    @model_validator(mode="after")
    def resource_choice(self):
        if (self.build is None) == (self.retrieval.knowledge_graph_id is None):
            raise ValueError("Scegli un KG esistente oppure una nuova costruzione, non entrambi o nessuno")
        return self


class RetrievalSpecification(Contract):
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    config: RetrievalConfig

    @model_validator(mode="before")
    @classmethod
    def complete(cls, value):
        require_complete(value, "config", RetrievalConfig)
        return value


class ContextSpecification(Contract):
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    config: ContextConfig

    @model_validator(mode="before")
    @classmethod
    def complete(cls, value):
        require_complete(value, "config", ContextConfig)
        return value


class GenerationSpecification(Contract):
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    config: GenerateConfig

    @model_validator(mode="before")
    @classmethod
    def complete(cls, value):
        require_complete(value, "config", GenerateConfig)
        return value


class QuerySpecification(Contract):
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    operation: Literal["multi_query"]
    config: MultiQueryConfig

    @model_validator(mode="before")
    @classmethod
    def complete(cls, value):
        require_complete(value, "config", MultiQueryConfig)
        return value


class IndexSelection(Contract):
    """Ordinals refer to choices in fingerprinted specialist reports, starting at zero."""

    mode: Literal["reuse", "rebuild"]
    chunking_candidate: int | None = Field(default=None, ge=0, le=2)
    parsing_candidate: int | None = Field(default=None, ge=0, le=2)

    @model_validator(mode="after")
    def explicit_choice(self):
        selected = self.chunking_candidate is not None or self.parsing_candidate is not None
        if selected != (self.mode == "rebuild"):
            raise ValueError("rebuild richiede parsing/chunking selezionati; reuse non li modifica")
        return self


class IndexSpecification(Contract):
    selection: IndexSelection
    chunking: ChunkConfig | None = None
    parsing: ParseConfig | None = None

    @model_validator(mode="after")
    def selected_configs(self):
        for name in ("chunking", "parsing"):
            if (getattr(self.selection, name + "_candidate") is None) != (getattr(self, name) is None):
                raise ValueError(f"Selezione e configurazione {name} non coincidono")
        return self


class ComponentMapping(Contract):
    component_id: str
    target: Literal[
        "base_index",
        "index_build",
        "knowledge_build",
        "query",
        "multi_query",
        "retrieval",
        "planner",
        "context",
        "generation",
        "evaluation",
    ]
    explanation: str = Field(min_length=1, max_length=1000)


class FlowgraphRecipe(Contract):
    """Only these proven templates are compilable; arbitrary architectures remain theoretical."""

    # Missing version remains readable as historical v1; it cannot be compiled again.
    schema_version: Literal[1, 2] = 1
    template: Literal["baseline", "graphrag", "agent_graphrag"]
    index_selection: IndexSelection | None = None
    query_spec: str | None = None
    retrieval_spec: str
    context_spec: str
    generation_spec: str
    component_mapping: list[ComponentMapping] = Field(min_length=1, max_length=24)


def knowledge_contracts():
    """Read-only capability description, built from the same models consumed by the runtime."""
    rules = {}
    for name, model in (
        ("build", BuildConfig),
        ("retrieval", GraphRetrievalConfig),
        ("planner", GraphAgentConfig),
    ):
        rules[name] = {
            field: "Vedi schema, configurazione e condizioni di esecuzione sotto."
            for field in model.model_fields
        }

    def note(domain, fields, description):
        for field in fields.split():
            rules[domain][field] = description

    note(
        "build",
        "term_mode custom_terms stopwords cooccurrence_window",
        "Estrazione cooccurrence o include_cooccurrence=true; custom_terms solo term_mode=custom.",
    )
    note("build", "entity_types relation_types", "Vincolo di estrazione solo method=llm_schema.")
    note(
        "build",
        "gleaning_passes extraction_output_tokens instructions require_relation_mentions "
        "directed_relations min_confidence cache_revision",
        "Estrazione method=llm_open o llm_schema; co-occorrenze restano non direzionate.",
    )
    note("build", "max_relations_per_chunk", "Limite relazioni LLM; non limita archi di co-occorrenza.")
    note(
        "build",
        "community_resolution community_levels",
        "Louvain su rete con archi; altre modalità non li usano.",
    )
    note("build", "random_seed", "Louvain/label_propagation; components deterministico.")
    note(
        "build",
        "max_summary_calls summary_output_tokens",
        "summary_mode=llm; comunità oltre cap usano extractive.",
    )
    note("build", "model", "Modello OpenRouter per estrazione LLM e/o sintesi LLM.")
    note("build", "evidence_limit", "Numero esempi di provenienza conservati, non numero delle menzioni.")
    note("build", "min_mentions", "Filtra entità anche nell'estrazione LLM.")
    note(
        "retrieval",
        "context_tokens",
        "IGNORATO dal retrieval; il budget effettivo appartiene a ContextConfig.",
    )
    note(
        "retrieval",
        "traversal hop_decay edge_weighting hub_penalty",
        "Espansione non-path; search_mode=paths usa il motore dei percorsi.",
    )
    note(
        "retrieval",
        "pagerank_alpha pagerank_iterations pagerank_tolerance",
        "Solo traversal=pagerank fuori da search_mode=paths.",
    )
    note(
        "retrieval",
        "path_source path_target max_paths path_metric path_search_budget",
        "Solo search_mode=paths; estremi espliciti evitano selezione seed densa.",
    )
    note(
        "retrieval",
        "community_level community_k community_query_weight",
        "Selezione comunità per search_mode=community o hybrid.",
    )
    note("retrieval", "community_only", "Limita ai chunk delle comunità solo se ne sono state selezionate.")
    note("retrieval", "chunk_scope chunk_text_weight graph_weight", "Fusione chunk solo chunk_mode!=none.")
    note(
        "retrieval",
        "rrf_k",
        "Costante condivisa da più fusioni; non un parametro indipendente per ogni fusione.",
    )
    note(
        "retrieval",
        "seed_mode",
        "dense/hybrid richiede vettori KG compatibili; endpoints paths espliciti li evitano.",
    )
    note("retrieval", "chunk_mode", "dense/hybrid richiede vettori chunk compatibili.")
    note(
        "retrieval",
        "max_hops max_neighbors max_visited_nodes max_visited_edges",
        "Limiti sia nelle traversate sia nel motore paths; max_neighbors tronca già l'adiacenza.",
    )
    note(
        "retrieval",
        "min_score max_per_document top_k",
        "Selezione finale chunk; top_k non controlla quanti passaggi entrano nel contesto.",
    )
    note(
        "retrieval",
        "filters section_contains",
        "Filtri iniziali sui chunk del KG. Nessun chunk ammissibile: ritorno vuoto prima della fusione.",
    )
    note("retrieval", "candidate_k", "Budget candidati del retrieval chunk in modalità chunk_mode attiva.")
    note("build", "sampling", "Solo quando max_chunks limita davvero i chunk selezionati.")
    note("build", "max_entities_per_chunk", "Limite entità per estrazione euristica e LLM.")
    note("build", "include_structure", "Struttura aggiunta; method=structure la impone anche se false.")
    note("build", "include_cooccurrence", "Aggiunge euristica anche all'estrazione LLM/structure.")
    schemas = {
        name: model.model_json_schema()
        for name, model in (
            ("build", BuildConfig),
            ("retrieval", GraphRetrievalConfig),
            ("planner", GraphAgentConfig),
        )
    }
    return {
        "schema_version": 1,
        "schema_hash": digest(schemas),
        "schemas": schemas,
        "defaults": {
            name: model().model_dump(mode="json")
            for name, model in (
                ("build", BuildConfig),
                ("retrieval", GraphRetrievalConfig),
                ("planner", GraphAgentConfig),
            )
        },
        "field_conditions": rules,
        "planner_mutable_fields": sorted(FIELDS),
        "planner_limits": LIMITS,
        "notes": [
            "Schema valido non implica risorse pronte o qualità misurata.",
            "Piano automatico: una decisione, campi fuori da planner_mutable_fields restano fissati.",
            "on_error=manual riprende il retrieval manuale senza applicare i massimi del planner.",
            "Nessuna estrazione, query o inferenza eseguita da questa consultazione.",
        ],
    }


SPECIFICATION_OWNERS = {
    "chunking_candidates": "chunking",
    "parsing_candidates": "documents",
    "memory_candidates": "memory",
    "graph_rag_candidates": "graph_rag",
    "retrieval_candidates": "classic_rag",
    "context_candidates": "context",
    "generation_candidates": "prompt",
    "query_candidates": "query",
}


def check_specialist_report(role, report):
    for field, owner in SPECIFICATION_OWNERS.items():
        choices = report.get(field, [])
        if choices and role != owner:
            raise ValueError(f"{field}: configurazione riservata allo specialista {owner}")
        if field not in {"chunking_candidates", "parsing_candidates", "memory_candidates"} and len(
            {choice["id"] for choice in choices}
        ) != len(choices):
            raise ValueError(f"{field}: ID delle specifiche duplicati")


def verified_choices(reports, role, field, profile_hash):
    report = reports.get(role, {})
    if report.get("profile_hash") != profile_hash:
        raise ValueError(f"Specifica {role} assente o riferita a un altro profilo")
    if report.get("hash") != digest({k: v for k, v in report.items() if k != "hash"}):
        raise ValueError(f"Report {role} modificato rispetto alla sua impronta")
    return report.get("report", {}).get(field, [])


def select_specification(reports, role, field, identifier, profile_hash):
    choices = verified_choices(reports, role, field, profile_hash)
    spec = next((c for c in choices if c["id"] == identifier), None)
    if spec is None:
        raise ValueError(f"Specifica {role}/{identifier} inesistente")
    return spec


def validate_component_mapping(component_ids, mapping_ids):
    """Require a one-to-one mapping and report exact recipe coverage gaps."""
    component_ids, mapping_ids = list(component_ids), list(mapping_ids)
    missing = sorted(set(component_ids) - set(mapping_ids))
    extra = sorted(set(mapping_ids) - set(component_ids))
    duplicates = sorted({identifier for identifier in mapping_ids if mapping_ids.count(identifier) > 1})
    if missing or extra or duplicates:
        raise ValueError(
            "La ricetta deve mappare ogni componente teorico esattamente una volta: "
            f"senza mapping={missing}; mapping senza componente={extra}; mapping duplicati={duplicates}"
        )


def recipe_specifications(design, reports, profile_hash):
    recipe = design.flowgraph_recipe
    if recipe is None:
        raise ValueError("Nessuna ricetta compilabile: il progetto rimane teorico")
    if recipe.schema_version != 2 or recipe.index_selection is None:
        raise ValueError(
            "Ricetta v1 incompleta: serve un progetto revisionato con ricetta v2, "
            "scelta esplicita dell'indice e specifiche query. Nessuna migrazione automatica."
        )
    index = {"selection": recipe.index_selection.model_dump(mode="json"), "chunking": None, "parsing": None}
    for name, role, ordinal in (
        ("chunking", "chunking", recipe.index_selection.chunking_candidate),
        ("parsing", "documents", recipe.index_selection.parsing_candidate),
    ):
        if ordinal is not None:
            choices = verified_choices(reports, role, name + "_candidates", profile_hash)
            if ordinal >= len(choices):
                raise ValueError(f"Scelta {name}/{ordinal} inesistente")
            index[name] = choices[ordinal]
    query = (
        select_specification(reports, "query", "query_candidates", recipe.query_spec, profile_hash)
        if recipe.query_spec is not None
        else None
    )
    graph_mode = recipe.template != "baseline"
    retrieval = select_specification(
        reports,
        "graph_rag" if graph_mode else "classic_rag",
        "graph_rag_candidates" if graph_mode else "retrieval_candidates",
        recipe.retrieval_spec,
        profile_hash,
    )
    context = select_specification(
        reports, "context", "context_candidates", recipe.context_spec, profile_hash
    )
    generation = select_specification(
        reports, "prompt", "generation_candidates", recipe.generation_spec, profile_hash
    )
    has_planner = graph_mode and retrieval["planner"] is not None
    if has_planner != (recipe.template == "agent_graphrag"):
        raise ValueError("Il template deve conservare la presenza o assenza del planner dello specialista")
    validate_component_mapping(
        [component.id for component in design.components],
        [mapping.component_id for mapping in recipe.component_mapping],
    )
    mappings = {m.component_id: m for m in recipe.component_mapping}
    allowed_stages = {
        "base_index": {"ingestion", "indexing"},
        "index_build": {"ingestion", "indexing"},
        "knowledge_build": {"indexing"},
        "query": {"query"},
        "multi_query": {"query"},
        "retrieval": {"retrieval"},
        "planner": {"query", "retrieval"},
        "context": {"context"},
        "generation": {"generation"},
        "evaluation": {"evaluation"},
    }
    targets = [m.target for m in recipe.component_mapping]
    for component in design.components:
        target = mappings[component.id].target
        if component.stage not in allowed_stages[target]:
            raise ValueError(f"{component.id}: il template non rappresenta lo stage {component.stage}")
        if target == "query":
            raise ValueError(f"{component.id}: query è solo l'ingresso; specifica l'operazione multi_query")
        if target == "multi_query" and query is None:
            raise ValueError("Multi-query senza configurazione dello specialista query")
        if target == "index_build" and recipe.index_selection.mode != "rebuild":
            raise ValueError("Costruzione indice mappata ma non selezionata")
        if target == "index_build" and component.stage == "ingestion" and index["parsing"] is None:
            raise ValueError("Nuovo parsing senza configurazione dello specialista documenti")
        if target == "base_index" and component.stage == "indexing" and index["chunking"] is not None:
            raise ValueError("Chunking nuovo mappato erroneamente sull'indice esistente")
        if target == "base_index" and component.stage == "ingestion" and index["parsing"] is not None:
            raise ValueError("Parsing nuovo mappato erroneamente sull'indice esistente")
        if target == "planner" and not has_planner:
            raise ValueError("Componente planner senza configurazione dello specialista")
        if target == "knowledge_build" and (not graph_mode or retrieval["build"] is None):
            raise ValueError("Componente costruzione KG senza nuova risorsa")
    for target in ("retrieval", "context", "generation"):
        if targets.count(target) != 1:
            raise ValueError(f"La ricetta richiede esattamente un componente {target}")
    for target in ("query", "planner", "knowledge_build"):
        if targets.count(target) > 1:
            raise ValueError(f"Il template supporta un solo componente {target}")
    if targets.count("multi_query") != int(query is not None):
        raise ValueError("La specifica query richiede esattamente un mapping multi_query")
    if recipe.index_selection.mode == "rebuild" and "index_build" not in targets:
        raise ValueError("Manca il mapping della costruzione indice")
    if graph_mode and retrieval["build"] is None and recipe.index_selection.mode == "rebuild":
        raise ValueError("Un KG esistente non può essere associato al nuovo indice non ancora costruito")
    if has_planner and targets.count("planner") != 1:
        raise ValueError("Manca il mapping del planner teorico")
    if graph_mode and retrieval["build"] is not None and targets.count("knowledge_build") != 1:
        raise ValueError("Manca il mapping della costruzione KG")
    return {
        "retrieval": retrieval,
        "context": context,
        "generation": generation,
        "query": query,
        "index": index,
    }


class CompilationDecisions(Contract):
    schema_version: Literal[1, 2] = 1
    retrieval: GraphRAGSpecification | RetrievalSpecification
    context: ContextSpecification
    generation: GenerationSpecification
    query: QuerySpecification | None = None
    index: IndexSpecification | None = None
    profile_hash: str
    base_index_id: str
    report_hashes: dict[str, str]
