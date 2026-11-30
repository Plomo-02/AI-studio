# Runbook Cobalto — Novera 3.2

Documento sintetico, release corrente.

## Identità e dipendenze
Il servizio Cobalto dipende direttamente dal servizio Duna.
L'ownership è definita esclusivamente nel registro delle responsabilità.

## Parametri di rete
Il timeout di Cobalto è 43 secondi.
Cobalto ammette al massimo 3 tentativi di retry dopo il primo invio.
Non confondere i parametri di Cobalto con quelli del servizio dipendente.

## Capacità e conservazione
Il batch massimo di Cobalto contiene 89 record.
La retention della coda di Cobalto è 97 minuti.

| Parametro | Valore per Cobalto |
| --- | --- |
| queue_name | novera-cobalto-v32 |
| batch_size | 89 |

## Diagnostica
Per l'errore NV-03-Q di Cobalto, sospendere il consumer e svuotare solo la coda di quarantena.
La coda principale contiene dati ancora validi.

## Esempio Python
```python
client.configure(service='Cobalto', timeout_seconds=43, retries=3)
```

## Separazione delle responsabilità
Questo runbook documenta Cobalto; per Duna consultare il suo runbook. L'assenza di una configurazione non autorizza a inventarla.
