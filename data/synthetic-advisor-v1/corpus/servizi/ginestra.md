# Runbook Ginestra — Novera 3.2

Documento sintetico, release corrente.

## Identità e dipendenze
Il servizio Ginestra dipende direttamente dal servizio Iris.
L'ownership è definita esclusivamente nel registro delle responsabilità.

## Parametri di rete
Il timeout di Ginestra è 101 secondi.
Ginestra ammette al massimo 7 tentativi di retry dopo il primo invio.
Non confondere i parametri di Ginestra con quelli del servizio dipendente.

## Capacità e conservazione
Il batch massimo di Ginestra contiene 179 record.
La retention della coda di Ginestra è 191 minuti.

| Parametro | Valore per Ginestra |
| --- | --- |
| queue_name | novera-ginestra-v32 |
| batch_size | 179 |

## Diagnostica
Per l'errore NV-07-Q di Ginestra, sospendere il consumer e svuotare solo la coda di quarantena.
La coda principale contiene dati ancora validi.

## Esempio Python
```python
client.configure(service='Ginestra', timeout_seconds=101, retries=7)
```

## Separazione delle responsabilità
Questo runbook documenta Ginestra; per Iris consultare il suo runbook. L'assenza di una configurazione non autorizza a inventarla.
