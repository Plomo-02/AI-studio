# Runbook Iris — Novera 3.2

Documento sintetico, release corrente.

## Identità e dipendenze
Il servizio Iris dipende direttamente dal servizio Aster.
L'ownership è definita esclusivamente nel registro delle responsabilità.

## Parametri di rete
Il timeout di Iris è 109 secondi.
Iris ammette al massimo 8 tentativi di retry dopo il primo invio.
Non confondere i parametri di Iris con quelli del servizio dipendente.

## Capacità e conservazione
Il batch massimo di Iris contiene 211 record.
La retention della coda di Iris è 223 minuti.

| Parametro | Valore per Iris |
| --- | --- |
| queue_name | novera-iris-v32 |
| batch_size | 211 |

## Diagnostica
Per l'errore NV-08-Q di Iris, sospendere il consumer e svuotare solo la coda di quarantena.
La coda principale contiene dati ancora validi.

## Esempio Python
```python
client.configure(service='Iris', timeout_seconds=109, retries=8)
```

## Separazione delle responsabilità
Questo runbook documenta Iris; per Aster consultare il suo runbook. L'assenza di una configurazione non autorizza a inventarla.
