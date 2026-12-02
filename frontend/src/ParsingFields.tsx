import { StringListInput } from './StringListInput';

type Config = Record<string, unknown>;

export function ParsingFields({
  value: parse,
  onChange: p,
  disabled,
  hasPdf = true,
  hasMarkdown = true,
  model = '',
  labelPrefix = '',
}: {
  value: Config;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
  hasPdf?: boolean;
  hasMarkdown?: boolean;
  model?: string;
  labelPrefix?: string;
}) {
  const select = (
    target: Config,
    change: (key: string, value: unknown) => void,
    key: string,
    label: string,
    choices: Record<string, string>,
  ) => (
    <label>
      {label}
      <select
        aria-label={labelPrefix + label}
        disabled={disabled}
        value={String(target[key] ?? '')}
        onChange={e => change(key, e.target.value)}
      >
        {Object.entries(choices).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );
  const n = (
    target: Config,
    change: (key: string, value: unknown) => void,
    key: string,
    label: string,
    min: number,
    max: number,
    step = 1,
  ) => (
    <label>
      {label}
      <input
        aria-label={labelPrefix + label}
        disabled={disabled}
        type="number"
        min={min}
        max={max}
        step={step}
        value={Number(target[key] ?? min)}
        onChange={e => change(key, Number(e.target.value))}
      />
    </label>
  );

  const explicitHeaders = Array.isArray(parse.explicit_headers)
    ? parse.explicit_headers.map(String)
    : [];
  const htmlExcludeTags = Array.isArray(parse.html_exclude_tags)
    ? parse.html_exclude_tags.map(String)
    : ['script', 'style', 'nav', 'footer', 'aside', 'noscript'];

  return (
    <div className="parsing-fields">
      <p className="chunk-note">
        Tabelle, strategie immagini e chunking valgono per PDF, Markdown, Office (DOCX, XLSX, CSV,
        PPTX) e HTML. OCR della pagina, DPI e motore PDF riguardano soltanto i PDF. Per leggere il
        testo nelle immagini Markdown scegli Solo trascrizione OCR in Strategia immagini.
      </p>
      <div className="setup-grid">
        {hasPdf &&
          select(parse, p, 'mode', 'Parser PDF', {
            text: 'Testo semplice',
            layout: 'Layout e tabelle locali',
            vision: 'Pagina via modello multimodale',
            openrouter_pdf: 'PDF via parser OpenRouter',
          })}
        {hasPdf &&
          select(parse, p, 'ocr', 'OCR delle pagine', {
            off: 'Disattivato',
            auto: 'Automatico · pagine con poco testo',
            all: 'Tutte le pagine',
          })}
        {hasPdf && n(parse, p, 'min_text_chars', 'Soglia caratteri per OCR automatico', 0, 500)}
        <label>
          Modello parsing e immagini
          <input
            aria-label={labelPrefix + 'Modello parsing e immagini'}
            list="vision-models"
            placeholder={model}
            value={String(parse.model ?? '')}
            disabled={disabled}
            onChange={e => p('model', e.target.value || null)}
          />
        </label>
        {select(parse, p, 'output_adapter', 'Adattatore output del parser', {
          json: 'JSON validato · consigliato',
          auto: 'Automatico · JSON o testo',
          markdown: 'Markdown',
          text: 'Testo semplice',
        })}
        {hasPdf &&
          parse.mode === 'openrouter_pdf' &&
          select(parse, p, 'pdf_engine', 'Motore PDF OpenRouter', {
            native: 'Supporto PDF nativo del modello',
            'cloudflare-ai': 'Cloudflare AI',
            'mistral-ocr': 'Mistral OCR',
          })}
      </div>
      <details className="setup-details">
        <summary>Tabelle: rilevamento, intestazioni e rappresentazione</summary>
        <div className="setup-grid">
          {hasPdf &&
            select(parse, p, 'table_detection', 'Rilevamento tabelle', {
              auto: 'Automatico · linee poi allineamento',
              lines: 'Bordi e linee',
              text: 'Allineamento del testo',
              none: 'Disattivato',
            })}
          {hasMarkdown && (
            <label className="setup-check">
              <input
                type="checkbox"
                aria-label={labelPrefix + 'Ricostruisci tabelle Markdown'}
                disabled={disabled}
                checked={Boolean(parse.markdown_tables ?? true)}
                onChange={e => p('markdown_tables', e.target.checked)}
              />
              Ricostruisci tabelle Markdown · sintassi con separatori
            </label>
          )}
          {select(parse, p, 'table_strategy', 'Strategia tabelle', {
            header_rows: 'Intestazioni ripetute + righe',
            key_value: 'Coppie colonna: valore',
            markdown: 'Tabella Markdown completa',
            json: 'JSON strutturato',
            html: 'Tabella HTML',
            dual: 'Tabella completa + righe',
            plain: 'Testo con tabulazioni',
          })}
          {select(parse, p, 'header_policy', 'Intestazioni tabella', {
            first_rows: 'Prime righe · anche multilivello',
            explicit: 'Nomi espliciti',
            none: 'Nessuna · nomi colonna generati',
          })}
          {parse.header_policy === 'first_rows' &&
            n(parse, p, 'header_rows', 'Righe di intestazione', 1, 5)}
          {parse.header_policy === 'explicit' && (
            <label>
              Nomi delle colonne
              <StringListInput
                label={labelPrefix + 'Nomi delle colonne'}
                placeholder="Colonna 1, Colonna 2"
                disabled={disabled}
                value={explicitHeaders}
                onChange={values => p('explicit_headers', values)}
              />
            </label>
          )}
          {n(parse, p, 'rows_per_block', 'Righe contenuto per blocco', 1, 100)}
          <label className="setup-check">
            <input
              type="checkbox"
              aria-label={labelPrefix + 'Riempi celle vuote con il valore sopra'}
              disabled={disabled}
              checked={Boolean(parse.fill_merged_cells)}
              onChange={e => p('fill_merged_cells', e.target.checked)}
            />
            Riempi celle vuote con il valore sopra · euristica per celle unite
          </label>
        </div>
      </details>
      <details className="setup-details">
        <summary>Immagini, grafici e diagrammi</summary>
        <div className="setup-grid">
          {select(parse, p, 'image_strategy', 'Strategia immagini', {
            description: 'Descrizione multimodale · default',
            description_ocr: 'Descrizione + trascrizione testo',
            ocr: 'Solo trascrizione OCR',
            caption: 'Solo contesto testuale · nessun LLM',
            regions: 'Descrizioni separate per pannello/regione',
            skip: 'Ignora immagini',
          })}
          {hasPdf &&
            select(parse, p, 'image_source', 'Regioni da analizzare', {
              auto: 'Immagini e fallback diagrammi vettoriali',
              embedded: 'Solo immagini incorporate',
              page: 'Intera pagina come figura',
            })}
          {n(parse, p, 'image_context_chars', 'Caratteri di contesto per immagine', 0, 5000)}
          {hasPdf && n(parse, p, 'min_image_area', 'Area minima immagine nella pagina', 0, 1, 0.01)}
        </div>
        <p>
          Le descrizioni entrano nel chunking scelto, con riferimento all’immagine originale. Le
          modalità con modello analizzano anche assi, legende, frecce e relazioni; i contenuti
          generati sono marcati nella provenienza.
        </p>
      </details>
      <details className="setup-details">
        <summary>Limiti, rendering e gestione degli errori</summary>
        <div className="setup-grid">
          {hasPdf && n(parse, p, 'max_pages', 'Massimo pagine per PDF', 1, 300)}
          {hasPdf && n(parse, p, 'dpi', 'Risoluzione rendering DPI', 72, 216)}
          {n(parse, p, 'max_image_side', 'Lato massimo immagini in pixel', 512, 3000)}
          {n(parse, p, 'max_output_tokens', 'Token output per chiamata parsing', 256, 16384)}
          {select(parse, p, 'on_error', 'Errori di parsing', {
            stop: 'Interrompi e segnala',
            skip: 'Continua e segnala copertura parziale',
          })}
          <label>
            Revisione cache parsing
            <input
              aria-label={labelPrefix + 'Revisione cache parsing'}
              disabled={disabled}
              value={String(parse.cache_revision ?? 'pdf-elements-v1')}
              onChange={e => p('cache_revision', e.target.value)}
            />
          </label>
        </div>
      </details>
      <details className="advanced-drawer">
        <summary>Opzioni avanzate formati Office / Web / Vision</summary>
        <div className="setup-grid">
          {n(parse, p, 'max_rows_per_sheet', 'Massimo righe per foglio (XLSX/CSV)', 10, 100000)}
          <label className="setup-check">
            <input
              type="checkbox"
              aria-label={labelPrefix + 'Includi note del relatore (PPTX)'}
              disabled={disabled}
              checked={Boolean(parse.include_speaker_notes ?? true)}
              onChange={e => p('include_speaker_notes', e.target.checked)}
            />
            Includi note del relatore (PPTX)
          </label>
          <label className="setup-check">
            <input
              type="checkbox"
              aria-label={labelPrefix + 'Estrai immagini embedded (DOCX/PPTX)'}
              disabled={disabled}
              checked={Boolean(parse.office_extract_images)}
              onChange={e => p('office_extract_images', e.target.checked)}
            />
            Estrai immagini embedded (DOCX/PPTX)
          </label>
          <label>
            Tag HTML da escludere
            <StringListInput
              label={labelPrefix + 'Tag HTML da escludere'}
              placeholder="script, style, nav, footer, aside, noscript"
              disabled={disabled}
              value={htmlExcludeTags}
              onChange={values => p('html_exclude_tags', values)}
            />
          </label>
          <label>
            Selettore CSS principale (HTML)
            <input
              aria-label={labelPrefix + 'Selettore CSS principale (HTML)'}
              placeholder="es. main, article, #content"
              disabled={disabled}
              value={String(parse.html_main_selector ?? '')}
              onChange={e => p('html_main_selector', e.target.value)}
            />
          </label>
          <label>
            Prompt personalizzato Vision
            <input
              aria-label={labelPrefix + 'Prompt personalizzato Vision'}
              placeholder="Istruzioni aggiuntive per immagini/diagrammi…"
              disabled={disabled}
              value={String(parse.vision_prompt ?? '')}
              onChange={e => p('vision_prompt', e.target.value)}
            />
          </label>
        </div>
      </details>
    </div>
  );
}
