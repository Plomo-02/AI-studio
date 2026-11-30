# Runbook Faro — Novera 3.2

Documento sintetico, release corrente.

## Identità e dipendenze
Il servizio Faro dipende direttamente dal servizio Ginestra.
L'ownership è definita esclusivamente nel registro delle responsabilità.

## Parametri di rete
Il timeout di Faro è 83 secondi.
Faro ammette al massimo 6 tentativi di retry dopo il primo invio.
Non confondere i parametri di Faro con quelli del servizio dipendente.

## Capacità e conservazione
Il batch massimo di Faro contiene 157 record.
La retention della coda di Faro è 163 minuti.

| Parametro | Valore per Faro |
| --- | --- |
| queue_name | novera-faro-v32 |
| batch_size | 157 |

## Diagnostica
Per l'errore NV-06-Q di Faro, sospendere il consumer e svuotare solo la coda di quarantena.
La coda principale contiene dati ancora validi.

## Esempio Python
```python
client.configure(service='Faro', timeout_seconds=83, retries=6)
```

## Separazione delle responsabilità
Questo runbook documenta Faro; per Ginestra consultare il suo runbook. L'assenza di una configurazione non autorizza a inventarla.
