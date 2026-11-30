"""Additional documentation: command-line options, startup names, effective-field caveats and Markdown."""
import argparse
import ast
import json
from pathlib import Path
from raglab.cli import parser
ROOT=Path(__file__).resolve().parent
REPO=ROOT.parents[2]
NOTES=[
 {'scope':'retrieve','active_fields':['mode','top_k','filters','candidate_k','rrf_k','min_score','max_per_document','section_contains'],'ignored_fields':['context_tokens'],'note':'Budget effettivo del contesto sul nodo context; parametri non indipendenti dalla fusione delle query.','source':'src/raglab/composable.py:459'},
 {'scope':'context','active_fields':['context_tokens'],'accepted_but_ignored':['mode','top_k','filters','candidate_k','rrf_k','min_score','max_per_document','section_contains'],'note':'Condivide RetrievalConfig, ma non ripete ricerca o filtraggio configurabile.','source':'src/raglab/composable.py:643'},
 {'scope':'ChunkConfig','note':'Campi specifici attivi solo per strategia; overlap normalizzato a zero semantic/sentence_window; tokenizer fissato e compatibile; minimo semantico e parent validati.','source':'src/raglab/models.py:106'},
 {'scope':'ParseConfig/Markdown','active_fields':['markdown_tables','table_strategy','header_policy','header_rows','explicit_headers','rows_per_block','fill_merged_cells','image_strategy','image_context_chars','max_image_side','model','output_adapter','max_output_tokens','on_error','cache_revision'],'note':'I campi PDF di mode/OCR/engine/pagine/dpi/source/area non governano il parsing Markdown.','source':'src/raglab/markdown_parsing.py:159'},
 {'scope':'ParseConfig/PDF remoto','note':'Whole-page extraction usa task fisso; image_strategy distingue skip, ma non tutti gli altri valori come nel percorso di immagini locali.','source':'src/raglab/document_parsing.py:205'},
 {'scope':'ParseConfig/tabelle','note':'header_rows solo first_rows; header espliciti devono corrispondere alle colonne; rows_per_block non modifica le serializzazioni dell’intera tabella; fill_merged_cells copia sopra, non ricostruisce geometria.','source':'src/raglab/pdf_models.py:171'},
 {'scope':'EmbeddingConfig','note':'send_dimensions controlla l’invio, dimensions anche la verifica. Normalizzazione L2 float32 fissa; timeout embedding 60 s, non il timeout generativo account; prezzo snapshot è metadato.','source':'src/raglab/embeddings.py:97'},
 {'scope':'MultiQueryConfig/HyDEConfig','note':'count è un massimo richiesto; duplicati rimossi. HyDE crea embedding_text e non fonti; max_words è in parte istruzione, non conteggio rigoroso di parole del parser.','source':'src/raglab/pipeline.py:141'},
 {'scope':'MMRConfig','note':'Nessuna query/modello; vettori richiesti; score normalizzati min-max; primo hit iniziale mantenuto anche lambda=0.','source':'src/raglab/pipeline.py:251'},
 {'scope':'RerankConfig','note':'Limiti documenti/byte causano rifiuto, non troncamento; endpoint rerank distinto dalla generazione; ordine dei passaggi fa parte della configurazione.','source':'src/raglab/reranking.py:16'},
 {'scope':'BuildConfig/estrazione','note':'Tipi vincolati solo llm_schema; direzione/confidence/provenienza relazioni si applicano al ramo LLM; co-occorrenze non sono relazioni semantiche gold e restano non dirette.','source':'src/raglab/knowledge/building.py:343'},
 {'scope':'BuildConfig/campi nascosti','note':'min_mentions può filtrare anche entità LLM. Se include_cooccurrence è attivo in modo LLM, i parametri euristici conservati ma nascosti in UI restano efficaci.','source':'src/raglab/knowledge/building.py:300'},
 {'scope':'BuildConfig/comunità','note':'Risoluzione/livelli per Louvain; seed per Louvain/LPA. max_summary_calls/output per LLM; oltre cap restano riassunti estrattivi. evidence_limit limita esempi citazionali, non conteggi di supporto.','source':'src/raglab/knowledge/building.py:505'},
 {'scope':'GraphRetrievalConfig/paths','note':'Paths usa gli estremi e budget di percorsi, non tutti i parametri degli altri algoritmi; due estremi espliciti bypassano seed densi.','source':'src/raglab/knowledge/retrieval.py:57'},
 {'scope':'GraphRetrievalConfig/fusione','note':'rrf_k condiviso fra seed ibridi, retrieval chunk, fusione grafo/chunk e multi-query. chunk_scope=index non salva il caso senza chunk del grafo eleggibili: ritorno anticipato.','source':'src/raglab/knowledge/retrieval.py:230'},
 {'scope':'GraphAgentConfig','note':'Decisione singola; solo FIELDS può cambiare. Campi/versione/filtri bloccati restano fissi; fallback manuale riusa il piano manuale non clampato dai massimi della decisione automatica.','source':'src/raglab/knowledge/agent.py:270'},
 {'scope':'AgentConfig/LoopConfig','note':'Porta model prevale sul parametro; limiti passi/tool si ripristinano per iterazione del loop, da contenere con budget globale; self_rag forza supporto documentale.','source':'src/raglab/agent_runtime.py:395'},
 {'scope':'RouterConfig/keywords','note':'Keyword sono sottostringhe case-insensitive. In questo ramo modello/prompt/output e connessione di decisione non governano una chiamata AI.','source':'src/raglab/agent_runtime.py:521'},
 {'scope':'RouterConfig/Jev-Laya','note':'Connessione e decision_model governano il servizio tipizzato; soglia/confidence/fallback sono distinti. Non è un adapter per generazione locale generale.','source':'src/raglab/decisions.py:61'},
 {'scope':'MemoryConfig','note':'Politica nodo prevale sulla conversazione; summary e retrieval hanno campi condizionali. Cronologia salvata non coincide con memoria inviata e non è fonte documentale.','source':'src/raglab/memory.py:21'},
 {'scope':'MCPToolsConfig','note':'selected con lista vuota significa nessuno; all con lista vuota significa tutti i permessi. Senza allow_writes il server deve dichiarare readOnlyHint=true.','source':'src/raglab/agent_runtime.py:62'},
 {'scope':'SearchRequest','note':'Assi su nodi attivi, prodotto cartesiano e deduplica; semantico rechunk richiede indici pre-costruiti. Incompleti restano senza punteggio aggregato; test dopo scelta dev.','source':'src/raglab/experiments.py:87'},
 {'scope':'AdvisorRequest','note':'design vieta benchmark/preparazioni e toglie tool; discussion_rounds/max_tool_calls non hanno controllo UI dedicato. Parametri costo/latency sono target, non budget monetario globale.','source':'src/raglab/advisor/models.py:61'},
 {'scope':'LLMConfig/generazione','note':'Gateway letterale OpenRouter; temperatura richiesta fissa 0; nessun top_p/seed/sampling esposto. Nodi e ruoli hanno cap ulteriori; visualizzare i valori effettivi.','source':'src/raglab/generation.py:38'},
 {'scope':'BM25','note':'k1/b e tokenizzazione fissi nel motore; nessun campo per field boosting/stemming/stopword in RetrievalConfig.','source':'src/raglab/retrieval.py:39'},
 {'scope':'Graph/topologia','note':'Massimo 64 nodi/192 archi, DAG e porte tipizzate; nessun canvas ingestion attuale. result_node deve produrre Answer; answer_merge seleziona e non sintetizza.','source':'src/raglab/graphs.py:29'},
]

def main():
 cli=[]
 def walk(p,command):
  for action in p._actions:
   if isinstance(action,argparse._SubParsersAction):
    for name,child in action.choices.items():walk(child,name)
   elif action.dest!='help':
    default=action.default
    if isinstance(default,Path):default=str(default)
    cli.append({'command':command,'field':action.dest,'options':action.option_strings,'default':default,
      'choices':list(action.choices)if action.choices is not None else None,'required':action.required,
      'type':getattr(action.type,'__name__',str(action.type)), 'owner':'system' if action.dest in {'workspace','tokenizer_dir','port','path','directory','output'} else 'chunking' if command=='ingest' and action.dest!='graph' else 'models' if command=='embed' else 'documents' if command in {'prepare','source'} else 'evaluation' if command=='evaluate' else 'assembler' if action.dest=='graph' else 'context' if action.dest=='context_tokens' else 'analyst' if action.dest=='question' else 'classic_rag'})
 walk(parser(),'global')
 (ROOT/'parametri-cli.json').write_text(json.dumps(cli,ensure_ascii=False,indent=2)+'\n')
 env=[]
 for file in REPO.joinpath('src/raglab').rglob('*.py'):
  tree=ast.parse(file.read_text())
  for n in ast.walk(tree):
   if not isinstance(n,ast.Call)or not n.args or not isinstance(n.args[0],ast.Constant):continue
   name=n.args[0].value
   if not isinstance(name,str)or not name.startswith(('RAG_','OPENROUTER_','LANGFUSE_')):continue
   fn=ast.unparse(n.func)
   if fn.endswith(('getenv','option','get')):
    env.append({'name':name,'source':str(file.relative_to(REPO))+':'+str(n.lineno),
      'secret_name_only':any(s in name for s in ['API_KEY','SECRET','PUBLIC_KEY']), 'value_read':False})
 (ROOT/'configurazione-avvio.json').write_text(json.dumps(env,ensure_ascii=False,indent=2)+'\n')
 (ROOT/'effetti-per-contesto.json').write_text(json.dumps(NOTES,ensure_ascii=False,indent=2)+'\n')
 families=json.loads((ROOT/'famiglie.json').read_text());schemas=json.loads((ROOT/'schemi-modelli.json').read_text());rows=json.loads((ROOT/'parametri.json').read_text())
 fmt=lambda v:json.dumps(v,ensure_ascii=False,separators=(',',':'))
 esc=lambda v:str(v).replace('|','\\|').replace('\n',' ')
 lines=['# Catalogo completo dei contratti configurabili','', 'Inventario del 9 novembre 2026. Default e limiti dal codice; nessuna configurazione privata o inferenza.',
 '', 'I contratti includono algoritmi, input, operazioni e campi riservati all’utente. I modelli annidati ricompaiono nei diversi contesti: non contare i percorsi come algoritmi indipendenti. I default factory sono definiti dagli schemi referenziati. Le condizioni runtime sono nel file effetti-per-contesto.json e nello studio.','']
 for family in families:
  schema=schemas[family['id']]
  lines += [f"## {family['id']}",'',f"Responsabile proposto: **{family['owner']}**. Campi diretti: {family['direct_fields']}. Fonte: `{family['source_file']}:{family['source_line']}`.",'', '| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |','| --- | --- | --- | --- | --- | --- |']
  for name,field in schema.get('properties',{}).items():
   entry=next(r for r in rows if r['qualified_model']==family['id']and r['path']==name)
   shape={k:v for k,v in field.items()if k in ['type','enum','const','$ref','anyOf','items','additionalProperties']}
   limits={k:v for k,v in field.items()if k in ['minimum','maximum','exclusiveMinimum','exclusiveMaximum','minLength','maxLength','pattern','minItems','maxItems','maxProperties']}
   default=fmt(field['default'])if 'default'in field else 'obbligatorio' if entry['required']else 'factory / schema annidato'
   lines.append('| '+' | '.join(map(esc,[f'`{name}`',default,fmt(shape),fmt(limits),entry['ui'],entry['owner']]))+' |')
  lines.append('')
 lines+=['## Parametri delle operazioni HTTP','', '[Schema completo delle operazioni](parametri-operazioni-api.json).','', '| Operazione | Campo | Posizione | Responsabile | Autorità |','| --- | --- | --- | --- | --- |']
 for row in json.loads((ROOT/'parametri-operazioni-api.json').read_text()):lines.append('| '+' | '.join(map(esc,[row['operation'],row['name'],row['location'],row['owner'],row['authority']]))+' |')
 lines+=['','## Avvio, variabili e CLI','', '[Opzioni CLI complete](parametri-cli.json), [nomi delle variabili supportate](configurazione-avvio.json). Non sono stati letti i valori.','', 'I nomi di credenziali documentano l’interfaccia di configurazione; non danno a un agente il permesso di leggerne o modificarne il valore. RAG_LLM_ENABLE_THINKING è una variabile rifiutata/deprecata, non una scelta supportata.']
 (ROOT/'CATALOGO_PARAMETRI.md').write_text('\n'.join(lines)+'\n')
 m=json.loads((ROOT/'manifest.json').read_text());m['cli_option_occurrences']=len(cli);m['startup_variable_occurrences']=len(env);m['runtime_caveat_records']=len(NOTES)
 (ROOT/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
 print({'cli_options':len(cli),'startup_references':len(env),'runtime_caveats':len(NOTES)})


if __name__=='__main__':main()
