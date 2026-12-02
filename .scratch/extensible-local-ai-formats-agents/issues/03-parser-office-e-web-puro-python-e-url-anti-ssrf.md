# 03: Parser Office e Web in puro Python (DOCX, XLSX, CSV, PPTX, HTML file e URL snapshot anti-SSRF)

**What to build:** Consentire l'upload, l'anteprima strutturata e l'indicizzazione di documenti aziendali (`DOCX`, `XLSX`, `CSV`, `PPTX`) e pagine Web (`HTML` locali o importate da singolo URL `http(s)://`) con estrazione deterministica locale in puro Python, guardrail su fogli grandi, immagini embedded opzionali via pipeline vision esistente e protezione anti-SSRF completa sui redirect URL.

**Blocked by:** 01: SearchablePicker trasversale, Progressive Disclosure e riorganizzazione di Impostazioni & Documenti

**Status:** resolved

- [x] L'upload e i piani di parsing supportano `.docx`, `.xlsx`, `.csv`, `.pptx`, `.html` e `.htm` in puro Python senza dipendenze binarie esterne
- [x] `DOCX` conserva la gerarchia `H1..H6`, paragrafi e tabelle; `PPTX` estrae `TextUnit` per slide con toggle configurabile per note relatore; `DOCX` e `PPTX` possono estrarre opzionalmente immagini embedded tramite la pipeline vision/caption esistente
- [x] `XLSX` e `CSV` creano un `TextUnit` per foglio, suddividono le righe in blocchi con intestazioni colonne ripetute (`rows_per_block`) e applicano `max_rows_per_sheet` con warning esplicito in caso di troncamento
- [x] `HTML` ripulisce tag/blocchi rumorosi (`script`, `style`, `nav`, `footer`, `aside` personalizzabili in *Opzioni avanzate*) preservando heading, liste e tabelle
- [x] L'endpoint di import da URL scarica una singola pagina pubblica salvando lo snapshot HTML raw immutabile con `source_url` e `fetched_at` e blocca indirizzi `localhost`/privati/link-local anche attraverso redirect HTTP (timeout 15s, max 20 MiB)
- [x] Lo stepper di *Documenti & Ingestion* e `SearchablePicker` permettono di importare file Office/HTML/URL, filtrare per formato e regolare le relative opzioni avanzate, verificati end-to-end via pytest

## Comments

- **Dependencies & Contracts:** Aggiunte `python-docx>=1.1,<2`, `openpyxl>=3.1,<4`, `python-pptx>=1.0,<2` e `beautifulsoup4>=4.12,<5` in `pyproject.toml` (sincronizzate in `uv.lock`). Esteso `Document.format` in `src/raglab/models.py` a `markdown | pdf | docx | xlsx | csv | pptx | html` ed esteso `ParseConfig` in `src/raglab/pdf_models.py` con `max_rows_per_sheet`, `include_speaker_notes`, `html_exclude_tags`, `html_main_selector`, `vision_prompt` e `office_extract_images`.
- **Pure-Python Parsers & Anti-SSRF URL Snapshot:** Creato `src/raglab/office_web_parsing.py` con `office_web_plan`, `parse_office_web` e `fetch_url_snapshot`, integrato in `document_parsing.py`, `parsing.py`, `import_api.py` (`POST /api/imports/from-url`, upload whitelist estesa, metadata `source_url`/`fetched_at`, download `/original` multi-formato), `reporting.py` e `service.py`.
- **Frontend UI:** Aggiornati `frontend/src/DocumentsIngestionPanel.tsx`, `frontend/src/ParsingFields.tsx` e `frontend/src/documentFormats.ts` con `accept` esteso, sezione compatta *Importa da URL* in Step 1, chip di filtro formato (`Tutti`, `PDF`, `Markdown`, `Office`, `HTML`) + badge formato (`DOCX`, `XLSX`, `CSV`, `PPTX`, `HTML`), e cassetto `<details className="advanced-drawer">` per le opzioni Office / Web / Vision.
- **Verification:** Verificati `ruff check src tests`, `pytest` (inclusa `tests/test_office_web_parsing.py`), `npx tsc --noEmit` e `npm test` (inclusa `frontend/src/__tests__/documentFormats.test.ts`).
