# Runbook Aster — Novera 3.2

Documento sintetico, release corrente.

## Identità e dipendenze
Il servizio Aster dipende direttamente dal servizio Boreal.
L'ownership è definita esclusivamente nel registro delle responsabilità.

## Parametri di rete
Il timeout di Aster è 17 secondi.
Aster ammette al massimo 2 tentativi di retry dopo il primo invio.
Non confondere i parametri di Aster con quelli del servizio dipendente.

## Capacità e conservazione
Il batch massimo di Aster contiene 41 record.
La retention della coda di Aster è 53 minuti.

| Parametro | Valore per Aster |
| --- | --- |
| queue_name | novera-aster-v32 |
| batch_size | 41 |

## Diagnostica
Per l'errore NV-01-Q di Aster, sospendere il consumer e svuotare solo la coda di quarantena.
La coda principale contiene dati ancora validi.

## Esempio Python
```python
client.configure(service='Aster', timeout_seconds=17, retries=2)
```

## Separazione delle responsabilità
Questo runbook documenta Aster; per Boreal consultare il suo runbook. L'assenza di una configurazione non autorizza a inventarla.
