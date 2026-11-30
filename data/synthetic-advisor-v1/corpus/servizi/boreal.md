# Runbook Boreal — Novera 3.2

Documento sintetico, release corrente.

## Identità e dipendenze
Il servizio Boreal dipende direttamente dal servizio Cobalto.
L'ownership è definita esclusivamente nel registro delle responsabilità.

## Parametri di rete
Il timeout di Boreal è 29 secondi.
Boreal ammette al massimo 4 tentativi di retry dopo il primo invio.
Non confondere i parametri di Boreal con quelli del servizio dipendente.

## Capacità e conservazione
Il batch massimo di Boreal contiene 67 record.
La retention della coda di Boreal è 71 minuti.

| Parametro | Valore per Boreal |
| --- | --- |
| queue_name | novera-boreal-v32 |
| batch_size | 67 |

## Diagnostica
Per l'errore NV-02-Q di Boreal, sospendere il consumer e svuotare solo la coda di quarantena.
La coda principale contiene dati ancora validi.

## Esempio Python
```python
client.configure(service='Boreal', timeout_seconds=29, retries=4)
```

## Separazione delle responsabilità
Questo runbook documenta Boreal; per Cobalto consultare il suo runbook. L'assenza di una configurazione non autorizza a inventarla.
