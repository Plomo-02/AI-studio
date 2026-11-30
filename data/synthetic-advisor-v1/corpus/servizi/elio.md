# Runbook Elio — Novera 3.2

Documento sintetico, release corrente.

## Identità e dipendenze
Il servizio Elio dipende direttamente dal servizio Faro.
L'ownership è definita esclusivamente nel registro delle responsabilità.

## Parametri di rete
Il timeout di Elio è 73 secondi.
Elio ammette al massimo 1 tentativi di retry dopo il primo invio.
Non confondere i parametri di Elio con quelli del servizio dipendente.

## Capacità e conservazione
Il batch massimo di Elio contiene 139 record.
La retention della coda di Elio è 149 minuti.

| Parametro | Valore per Elio |
| --- | --- |
| queue_name | novera-elio-v32 |
| batch_size | 139 |

## Diagnostica
Per l'errore NV-05-Q di Elio, sospendere il consumer e svuotare solo la coda di quarantena.
La coda principale contiene dati ancora validi.

## Esempio Python
```python
client.configure(service='Elio', timeout_seconds=73, retries=1)
```

## Separazione delle responsabilità
Questo runbook documenta Elio; per Faro consultare il suo runbook. L'assenza di una configurazione non autorizza a inventarla.
