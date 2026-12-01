# 03: Parser Office e Web in puro Python (DOCX, XLSX, CSV, PPTX, HTML file e URL snapshot anti-SSRF)

**What to build:** Consentire l'upload, l'anteprima strutturata e l'indicizzazione di documenti aziendali (`DOCX`, `XLSX`, `CSV`, `PPTX`) e pagine Web (`HTML` locali o importate da singolo URL `http(s)://`) con estrazione deterministica locale in puro Python, guardrail su fogli grandi, immagini embedded opzionali via pipeline vision esistente e protezione anti-SSRF completa sui redirect URL.

**Blocked by:** 01: SearchablePicker trasversale, Progressive Disclosure e riorganizzazione di Impostazioni & Documenti

**Status:** ready-for-agent

- [ ] L'upload e i piani di parsing supportano `.docx`, `.xlsx`, `.csv`, `.pptx`, `.html` e `.htm` in puro Python senza dipendenze binarie esterne
- [ ] `DOCX` conserva la gerarchia `H1..H6`, paragrafi e tabelle; `PPTX` estrae `TextUnit` per slide con toggle configurabile per note relatore; `DOCX` e `PPTX` possono estrarre opzionalmente immagini embedded tramite la pipeline vision/caption esistente
- [ ] `XLSX` e `CSV` creano un `TextUnit` per foglio, suddividono le righe in blocchi con intestazioni colonne ripetute (`rows_per_block`) e applicano `max_rows_per_sheet` con warning esplicito in caso di troncamento
- [ ] `HTML` ripulisce tag/blocchi rumorosi (`script`, `style`, `nav`, `footer`, `aside` personalizzabili in *Opzioni avanzate*) preservando heading, liste e tabelle
- [ ] L'endpoint di import da URL scarica una singola pagina pubblica salvando lo snapshot HTML raw immutabile con `source_url` e `fetched_at` e blocca indirizzi `localhost`/privati/link-local anche attraverso redirect HTTP (timeout 15s, max 20 MiB)
- [ ] Lo stepper di *Documenti & Ingestion* e `SearchablePicker` permettono di importare file Office/HTML/URL, filtrare per formato e regolare le relative opzioni avanzate, verificati end-to-end via pytest
