# Runbook Duna — Novera 3.2

Documento sintetico, release corrente.

## Identità e dipendenze
Il servizio Duna dipende direttamente dal servizio Elio.
L'ownership è definita esclusivamente nel registro delle responsabilità.

## Parametri di rete
Il timeout di Duna è 61 secondi.
Duna ammette al massimo 5 tentativi di retry dopo il primo invio.
Non confondere i parametri di Duna con quelli del servizio dipendente.

## Capacità e conservazione
Il batch massimo di Duna contiene 113 record.
La retention della coda di Duna è 127 minuti.

| Parametro | Valore per Duna |
| --- | --- |
| queue_name | novera-duna-v32 |
| batch_size | 113 |

## Diagnostica
Per l'errore NV-04-Q di Duna, sospendere il consumer e svuotare solo la coda di quarantena.
La coda principale contiene dati ancora validi.

## Esempio Python
```python
client.configure(service='Duna', timeout_seconds=61, retries=5)
```

## Separazione delle responsabilità
Questo runbook documenta Duna; per Elio consultare il suo runbook. L'assenza di una configurazione non autorizza a inventarla.
