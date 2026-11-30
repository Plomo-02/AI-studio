# Sezione Golden dataset

La barra laterale contiene **Golden dataset**, separato da Documenti e dal pannello degli esperimenti. Il corpus contiene i documenti da consultare; il golden dataset contiene domande, risposte attese e riferimenti usati per valutarne il comportamento.

La sezione permette di creare domande manualmente o importare JSON/CSV con l'editor condiviso con gli esperimenti. Ogni domanda può avere risposta attesa, dichiarazione di non rispondibilità, split dev/test e passaggi di supporto. Le citazioni testuali vengono risolte sul documento canonico dal backend. Gli intervalli restano validi quando cambia soltanto il chunking.

Il selettore mostra i dataset dell'account. L'ispezione visualizza conteggi, domande, risposte e anteprime dei passaggi realmente salvati, con nome del documento e intervalli. Segnala risposte o fonti mancanti e differenze fra corpus di origine e corpus attuale. La validità del riferimento non certifica automaticamente la correttezza della risposta annotata.

**Crea nuova versione** apre una copia modificabile nel formato JSON dell'editor: il salvataggio produce un nuovo identificativo e conserva la versione precedente. **Esporta golden dataset** scarica il JSON, importabile nuovamente. **Usa negli esperimenti** salva la scelta per account e corpus, torna al grafo e apre Sperimenta parametri sul dataset scelto. La scelta resta dopo il refresh e viene condivisa anche con un pannello esperimenti già aperto.

La nuova ispezione usa `GET /api/datasets/{id}/inspect?index_id=...`. Non chiama modelli o servizi esterni. Legge le fonti dalla versione di indice di origine, valida gli intervalli sul corpus attuale e conserva le domande prive di annotazioni come tali, senza inventare riferimenti. Sono mostrate anteprime limitate degli estratti; l'esportazione conserva tutte le annotazioni.

Il consulente per progettare grafi è implementato dal 3 novembre: può usare questo dataset per confrontare i candidati sui dev e verificare separatamente il test. Comportamento e limiti correnti nella [guida del consulente](CONSULENTE.md); la proposta iniziale conserva soltanto il progetto storico.
