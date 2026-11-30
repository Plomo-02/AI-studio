# Registro offline degli errori del counselor

Ricostruzione di chiamate reali archiviate, non una nuova valutazione LLM.
Zero chiamate modello nuove. I replay controllano schema e porte; non eseguono risorse o pipeline.

| Ruolo | Chiamate completate | Errori trasporto | Output/tool rifiutati | Recuperati nella fase | Non recuperati |
| --- | ---: | ---: | ---: | ---: | ---: |
| analyst | 5 | 4 | 0 | 0 | 0 |
| architecture | 4 | 0 | 0 | 0 | 0 |
| assembler | 12 | 0 | 8 | 4 | 4 |
| chunking | 6 | 0 | 1 | 1 | 0 |
| classic_rag | 8 | 0 | 0 | 0 | 0 |
| coordinator | 5 | 0 | 0 | 0 | 0 |
| critic | 4 | 0 | 0 | 0 | 0 |
| documents | 4 | 0 | 0 | 0 | 0 |
| graph_rag | 11 | 0 | 2 | 2 | 0 |
| memory | 2 | 0 | 0 | 0 | 0 |
| prompt | 8 | 0 | 2 | 2 | 0 |
| rag_supervisor | 5 | 0 | 0 | 0 | 0 |
| tools | 4 | 0 | 0 | 0 | 0 |
| verifier | 4 | 0 | 0 | 0 | 0 |

Il denominatore delle percentuali nel JSON è il numero di risposte completate dello stesso ruolo.
Gli errori di autenticazione non sono errori di ragionamento dell’analista.
La tabella non rileva automaticamente le obiezioni o approvazioni semanticamente errate dei revisori.

Fixture storiche rifiutate dai validatori attuali: 13.
Eventi non associati con certezza: 0.
Subtotale storico riportato: 0.03406806 USD; costi sconosciuti: 4.

## Esito dei lavori

- **novera/create**: stato consulenza `failed`, proposta pronta `False`. Limite di passi raggiunto per Architetto assemblatore: Output non valido: 1 validation error for Bundle
- **novera/improve**: stato consulenza `incomplete`, proposta pronta `False`. Consultare gli esiti delle revisioni.
- **novera/memory**: stato consulenza `failed`, proposta pronta `True`. Risorse del grafo non pronte: Sono previste fino a 12 richieste: aumenta il budget o riduci i passi degli agenti
- **multihop**: stato consulenza `incomplete`, proposta pronta `False`. Consultare gli esiti delle revisioni.

## Verifica delle affermazioni dei revisori

- **claim-01 · critic · novera/improve**: Obiezione non supportata dai contratti: sono nodi del motore, e il template agent_graphrag non richiede un router aggiuntivo. Fonte: `novera/improve/consultation.json#/report/critic/issues/0`.
- **claim-02 · critic · multihop**: Il brief non richiede quei pesi e RetrievalConfig non espone quel parametro. Una possibile estensione non e un difetto strutturale del candidato corrente. Fonte: `multihop/consultation.json#/report/critic/issues/0`.
- **claim-03 · verifier · multihop**: La giustificazione cita una configurazione assente. Il candidato BM25 puo restare valido: questa osservazione non dimostra da sola che approvarlo fosse sbagliato. Fonte: `multihop/consultation.json#/report/verifier/summary`.
- **claim-04 · assembler · novera/improve**: Il filtro del benchmark esclude candidati con capability_gaps. Il candidato finisce escluso prima della misura; inoltre ha una risorsa da preparare, che rimane un impedimento distinto. Fonte: `novera/improve/consultation.json#/report/bundle/candidates/0/capability_gaps/0`.

Queste sono verifiche di singole affermazioni. Una giustificazione falsa non dimostra da sola che l'intera decisione fosse errata.

## Limiti

- Schema replay does not measure semantic quality, resolve resources or execute graphs.
- Review approval/rejection is not scored automatically from accepted booleans.
- Missing historical finish_reason and contract_hash remain null.
- Event matches require exact case, role, phase, usage and cost; ambiguity is never guessed.
- Repeated cached call events do not count as new provider attempts.
