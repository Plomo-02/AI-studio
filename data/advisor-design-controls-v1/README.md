# Controlli del progetto teorico

Sei brief dev scritti a mano, con due progetti ciascuno: controllo compatibile e
variante con un difetto deliberato. Tutti e dodici rispettano `PipelineDesign`.
Gli errori sono nel contenuto, non nella sintassi o nei riferimenti dei componenti.

Non sono risposte del counselor, domande holdout o un gold standard architetturale
validato da esseri umani. Le aspettative sono ipotesi di test esplicite rispetto
ai requisiti dichiarati, da esaminare prima di usare punteggi per scegliere modelli.

Rigenerazione senza inferenza:

```bash
.venv/bin/python -m scripts.build_advisor_design_controls
```

La valutazione di revisioni fornite separatamente controlla identità/versione
del progetto, schema, riferimenti e accordo con queste aspettative. Misura
approvazioni errate e rifiuti errati separatamente. Senza revisioni i casi
rimangono `pending` e il punteggio è `null`, non zero o successo.

```bash
.venv/bin/python -m scripts.evaluate_advisor_design_reviews \
  --output .cache/design-reviews-pending.json
```

Un file `--reviews` è una lista di oggetti con `case_id`, `design_hash` e `review`
(secondo `DesignReview` versione 2). Lo script non invoca mai modelli o tool.
