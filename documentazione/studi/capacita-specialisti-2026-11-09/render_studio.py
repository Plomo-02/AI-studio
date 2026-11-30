"""Standalone HTML reader for the source study; no network and no application changes."""
import html
import importlib.util
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
REPO=ROOT.parents[2]


def main():
 spec=importlib.util.spec_from_file_location('study_markdown_renderer',REPO/'scripts/render_advisor_interactions.py')
 module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 content,headings,roles=module.render((ROOT/'STUDIO_E_PIANO.md').read_text())
 cards=json.loads((ROOT/'piano-agenti.json').read_text());fields=json.loads((ROOT/'parametri.json').read_text())
 schemas=json.loads((ROOT/'schemi-modelli.json').read_text())
 rows=[{'group':r['qualified_model'],'path':r['path'],'owner':r['owner'],'surface':r['ui'],'authority':r['authority'],'schema':r['schema'],'source':r['source'],'model_id':r['qualified_model'],'collection':'schema'}for r in fields]
 for row in json.loads((ROOT/'parametri-operazioni-api.json').read_text()):
  rows.append({'group':row['operation'],'path':row['name'],'owner':row['owner'],'surface':row['location'],'authority':row['authority'],'schema':row['schema'],'source':{'file':'mappa-api.json'},'collection':'HTTP'})
 for row in json.loads((ROOT/'parametri-cli.json').read_text()):
  rows.append({'group':'CLI '+row['command'],'path':row['field'],'owner':row['owner'],'surface':'CLI','authority':'scope configurato','schema':row,'source':{'file':'src/raglab/cli.py'},'collection':'CLI'})
 for row in json.loads((ROOT/'configurazione-avvio.json').read_text()):
  rows.append({'group':'Configurazione avvio','path':row['name'],'owner':'system','surface':'avvio / ambiente','authority':'secret_name_only'if row['secret_name_only']else'configurazione di avvio; nessun valore letto','schema':row,'source':{'file':row['source']},'collection':'avvio'})
 data=json.dumps({'rows':rows,'schemas':schemas,'prompts':{c['id']:c for c in cards}},ensure_ascii=False).replace('<','\\u003c')
 nav=''.join(f'<a href="#{k}">{html.escape(v)}</a>'for k,v in headings)
 nav+='<a href="#catalogo">8. Catalogo filtrabile dei parametri</a>'
 options=''.join(f'<option value="{k}">{html.escape(v)}</option>'for k,v in roles)
 owners=sorted(set(r['owner']for r in rows))
 owners=''.join(f'<option value="{r}">{r}'+(' · proposto'if r in {'models','evaluation'}else'')+'</option>'for r in owners)
 css=module.STYLE+'''
.catalog-controls{display:flex;gap:12px;flex-wrap:wrap;margin:18px 0}.catalog-controls input{flex:2;min-width:200px}.catalog-controls input,.catalog-controls select{padding:10px;border:1px solid var(--line);border-radius:7px;max-width:100%}.catalog-controls select{flex:1;min-width:140px}.catalog-note{font-size:13px;color:var(--muted)}#parameter-rows button{border:0;background:transparent;text-align:left;padding:0;color:#086b60;overflow-wrap:anywhere;font:inherit}#parameter-rows td{max-width:290px;overflow-wrap:anywhere}.toolbar .back{margin-left:0;font-size:13px}#detail-json{max-height:50vh;overflow:auto;white-space:pre-wrap}.tool-note{background:#f8ecd7;padding:14px;border-radius:7px;color:#6c4c19;font-size:14px}.toolbar select{margin-left:auto}#count{white-space:nowrap}
'''
 script=r'''
const DATA=JSON.parse(document.getElementById('study-data').textContent);
const dialog=document.getElementById('detail');const title=document.getElementById('detail-title');const code=document.getElementById('detail-json');const meta=document.getElementById('detail-meta');let selectedRow=null;
document.getElementById('close').onclick=()=>dialog.close();dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close()});
document.addEventListener('click',e=>{const a=e.target.closest('a');if(!a)return;const match=a.getAttribute('href').match(/^prompts\/(.+)\.txt$/);if(!match||!DATA.prompts[match[1]])return;e.preventDefault();const p=DATA.prompts[match[1]];selectedRow=null;title.textContent=p.label;meta.textContent='Prompt proposto · non implementato · SHA-256 '+p.sha256;code.textContent=p.system;document.getElementById('full-model').hidden=true;dialog.showModal();});
document.getElementById('role-select').onchange=e=>{if(e.target.value)location.hash=e.target.value};document.getElementById('print').onclick=()=>window.print();
const query=document.getElementById('parameter-query'),owner=document.getElementById('owner'),collection=document.getElementById('collection');let limit=50;
function showRow(row){selectedRow=row;title.textContent=row.group+' · '+row.path;meta.textContent='Responsabile: '+row.owner+' · '+row.surface+' · '+row.authority;code.textContent=JSON.stringify({schema:row.schema,source:row.source},null,2);document.getElementById('full-model').hidden=!row.model_id;dialog.showModal();}
document.getElementById('full-model').onclick=()=>{if(selectedRow&&selectedRow.model_id)code.textContent=JSON.stringify(DATA.schemas[selectedRow.model_id],null,2)};
function renderRows(){const text=query.value.trim().toLowerCase();const filtered=DATA.rows.filter(r=>(!owner.value||r.owner===owner.value)&&(!collection.value||r.collection===collection.value)&&(!text||[r.group,r.path,r.owner,r.surface,JSON.stringify(r.schema)].join(' ').toLowerCase().includes(text)));const body=document.getElementById('parameter-rows');body.replaceChildren();for(const row of filtered.slice(0,limit)){const tr=document.createElement('tr');for(const value of [row.group,row.path,row.owner,row.surface]){const td=document.createElement('td');if(value===row.path){const b=document.createElement('button');b.textContent=value;b.onclick=()=>showRow(row);td.append(b);}else td.textContent=value;tr.append(td);}body.append(tr);}document.getElementById('count').textContent=filtered.length+' voci · '+Math.min(limit,filtered.length)+' visibili';document.getElementById('more').hidden=limit>=filtered.length;}
for(const input of [query,owner,collection])input.addEventListener('input',()=>{limit=50;renderRows()});document.getElementById('more').onclick=()=>{limit+=50;renderRows()};renderRows();
'''
 catalog=f'''<section aria-labelledby="catalogo"><h2 id="catalogo">8. Catalogo filtrabile dei parametri</h2><p>Cerca un campo, una famiglia, un valore ammesso o un responsabile. Clicca il nome del campo per schema, limiti e fonte. Il modello completo conserva anche le definizioni referenziate.</p><p class="catalog-note">{len(rows)} voci con ripetizioni per contesto: 908 percorsi di schema, 74 parametri operativi, 44 opzioni CLI e 33 riferimenti a variabili di avvio. Nessun valore privato letto. Il nome di un segreto non abilita l’agente a leggerlo.</p><div class="catalog-controls"><input id="parameter-query" type="search" placeholder="Esempio: pagerank, overlap, memory, model…" aria-label="Cerca parametro"><select id="owner" aria-label="Responsabile"><option value="">Tutti i responsabili</option>{owners}</select><select id="collection" aria-label="Tipo di parametro"><option value="">Tutti i contesti</option><option value="schema">Schemi</option><option value="HTTP">HTTP</option><option value="CLI">CLI</option><option value="avvio">Avvio</option></select></div><p id="count" aria-live="polite"></p><div class="table-wrap"><table><thead><tr><th>Famiglia / operazione</th><th>Parametro · apri schema</th><th>Responsabile</th><th>Accesso</th></tr></thead><tbody id="parameter-rows"></tbody></table></div><button id="more">Mostra altre 50 voci</button><p class="catalog-note">Gli effetti condizionali sono descritti nello studio e in <a href="effetti-per-contesto.json">effetti-per-contesto.json</a>. La classificazione UI proviene dai sorgenti, non da QA browser.</p><p><a href="CATALOGO_PARAMETRI.md">Catalogo completo Markdown</a> · <a href="parametri.csv">CSV</a> · <a href="TOOL_PROPOSTI.md">Tutti i contratti dei tool proposti</a></p></section>'''
 page=f'''<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>AI Studio — Piano delle capacità degli specialisti</title><style>{css}</style></head><body><nav aria-label="Indice dello studio"><div class="brand">AI Studio</div><p class="meta">STUDIO DEGLI SPECIALISTI · 09 NOV 2026</p><div class="links">{nav}</div><div class="nav-label">Allegati</div><a href="CATALOGO_PARAMETRI.md">Catalogo completo</a><a href="TOOL_PROPOSTI.md">Tool proposti</a><a href="piano-agenti.json">Piano agenti JSON</a><a href="manifest.json">Fonti e conteggi</a></nav><div class="workspace"><div class="toolbar"><a class="back" href="#catalogo">Cerca nei parametri</a><select id="role-select" aria-label="Vai a un agente"><option value="">Vai a un agente…</option>{options}</select><button id="print">Stampa / PDF</button></div><main><div class="masthead"><div class="stat"><strong>463</strong>campi diretti di schema</div><div class="stat"><strong>25</strong>tipi di nodo</div><div class="stat"><strong>16 + 2</strong>ruoli attuali + proposti</div><div class="stat"><strong>0</strong>chiamate OpenRouter</div></div><p class="tool-note">Piano non implementato. Prompt, tool nuovi e ruoli models/evaluation sono proposte. Il prodotto e i suoi dati rimangono invariati.</p>{content}{catalog}</main></div><dialog id="detail"><header><h2 id="detail-title">Dettaglio</h2><button id="close">Chiudi</button></header><p id="detail-meta" class="subtitle"></p><button id="full-model">Mostra modello completo</button><pre id="detail-json"></pre></dialog><script id="study-data" type="application/json">{data}</script><script>{script}</script></body></html>'''
 (ROOT/'studio.html').write_text(page)
 print({'html_bytes':len(page.encode()),'parameter_entries':len(rows),'agent_cards':len(roles),'proposed_prompts':len(cards)})


if __name__=='__main__':main()
