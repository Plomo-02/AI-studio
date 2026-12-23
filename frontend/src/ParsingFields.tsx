import { StringListInput } from './StringListInput';
import { useUIPreferences } from './uiPreferences';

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
  const { tr } = useUIPreferences();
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
        {tr(
          'Tabelle, strategie immagini e chunking valgono per PDF, Markdown, Office (DOCX, XLSX, CSV, PPTX) e HTML. OCR della pagina, DPI e motore PDF riguardano soltanto i PDF. Per leggere il testo nelle immagini Markdown scegli Solo trascrizione OCR in Strategia immagini.',
          'Tables, image strategies, and chunking apply to PDF, Markdown, Office (DOCX, XLSX, CSV, PPTX) and HTML. Page OCR, DPI and PDF engine apply to PDF only. To extract text inside Markdown images choose OCR transcription only in Image strategy.',
        )}
      </p>
      <div className="setup-grid">
        {hasPdf &&
          select(parse, p, 'mode', tr('Parser PDF', 'PDF Parser'), {
            text: tr('Testo semplice', 'Plain text'),
            layout: tr('Layout e tabelle locali', 'Local layout & tables'),
            vision: tr('Pagina via modello multimodale', 'Page via multimodal model'),
            openrouter_pdf: tr('PDF via parser OpenRouter', 'PDF via OpenRouter parser'),
          })}
        {hasPdf &&
          select(parse, p, 'ocr', tr('OCR delle pagine', 'Page OCR'), {
            off: tr('Disattivato', 'Off'),
            auto: tr('Automatico · pagine con poco testo', 'Auto · low-text pages'),
            all: tr('Tutte le pagine', 'All pages'),
          })}
        {hasPdf && n(parse, p, 'min_text_chars', tr('Soglia caratteri per OCR automatico', 'Min chars threshold for auto OCR'), 0, 500)}
        <label>
          {tr('Modello parsing e immagini', 'Parsing & vision model')}
          <input
            aria-label={labelPrefix + tr('Modello parsing e immagini', 'Parsing & vision model')}
            list="vision-models"
            placeholder={model}
            value={String(parse.model ?? '')}
            disabled={disabled}
            onChange={e => p('model', e.target.value.trim() || null)}
          />
        </label>
        {select(parse, p, 'output_adapter', tr('Adattatore output del parser', 'Parser output adapter'), {
          json: tr('JSON validato · consigliato', 'Validated JSON · recommended'),
          auto: tr('Automatico · JSON o testo', 'Auto · JSON or text'),
          markdown: 'Markdown',
          text: tr('Testo semplice', 'Plain text'),
        })}
        {hasPdf &&
          parse.mode === 'openrouter_pdf' &&
          select(parse, p, 'pdf_engine', tr('Motore PDF OpenRouter', 'OpenRouter PDF engine'), {
            native: tr('Supporto PDF nativo del modello', 'Model native PDF support'),
            'cloudflare-ai': 'Cloudflare AI',
            'mistral-ocr': 'Mistral OCR',
          })}
      </div>
      <details className="setup-details">
        <summary>{tr('Tabelle: rilevamento, intestazioni e rappresentazione', 'Tables: detection, headers & format')}</summary>
        <div className="setup-grid">
          {hasPdf &&
            select(parse, p, 'table_detection', tr('Rilevamento tabelle', 'Table detection'), {
              auto: tr('Automatico · linee poi allineamento', 'Auto · lines then alignment'),
              lines: tr('Bordi e linee', 'Borders and lines'),
              text: tr('Allineamento del testo', 'Text alignment'),
              none: tr('Disattivato', 'Off'),
            })}
          {hasMarkdown && (
            <label className="setup-check">
              <input
                type="checkbox"
                aria-label={labelPrefix + tr('Ricostruisci tabelle Markdown', 'Reconstruct Markdown tables')}
                disabled={disabled}
                checked={Boolean(parse.markdown_tables ?? true)}
                onChange={e => p('markdown_tables', e.target.checked)}
              />
              {tr('Ricostruisci tabelle Markdown · sintassi con separatori', 'Reconstruct Markdown tables · pipe syntax')}
            </label>
          )}
          {select(parse, p, 'table_strategy', tr('Strategia tabelle', 'Table strategy'), {
            header_rows: tr('Intestazioni ripetute + righe', 'Repeated headers + rows'),
            key_value: tr('Coppie colonna: valore', 'Column: value pairs'),
            markdown: tr('Tabella Markdown completa', 'Full Markdown table'),
            json: tr('JSON strutturato', 'Structured JSON'),
            html: tr('Tabella HTML', 'HTML table'),
            dual: tr('Tabella completa + righe', 'Full table + rows'),
            plain: tr('Testo con tabulazioni', 'Tab-delimited text'),
          })}
          {select(parse, p, 'header_policy', tr('Intestazioni tabella', 'Table headers'), {
            first_rows: tr('Prime righe · anche multilivello', 'First rows · incl. multi-level'),
            explicit: tr('Nomi espliciti', 'Explicit names'),
            none: tr('Nessuna · nomi colonna generati', 'None · generated column names'),
          })}
          {parse.header_policy === 'first_rows' &&
            n(parse, p, 'header_rows', tr('Righe di intestazione', 'Header rows'), 1, 5)}
          {parse.header_policy === 'explicit' && (
            <label>
              {tr('Nomi delle colonne', 'Column names')}
              <StringListInput
                label={labelPrefix + tr('Nomi delle colonne', 'Column names')}
                placeholder={tr('Colonna 1, Colonna 2', 'Column 1, Column 2')}
                disabled={disabled}
                value={explicitHeaders}
                onChange={values => p('explicit_headers', values)}
              />
            </label>
          )}
          {n(parse, p, 'rows_per_block', tr('Righe contenuto per blocco', 'Content rows per block'), 1, 100)}
          <label className="setup-check">
            <input
              type="checkbox"
              aria-label={labelPrefix + tr('Riempi celle vuote con il valore sopra', 'Fill empty cells from above')}
              disabled={disabled}
              checked={Boolean(parse.fill_merged_cells)}
              onChange={e => p('fill_merged_cells', e.target.checked)}
            />
            {tr('Riempi celle vuote con il valore sopra · euristica per celle unite', 'Fill empty cells from above · merged cells heuristic')}
          </label>
        </div>
      </details>
      <details className="setup-details">
        <summary>{tr('Immagini, grafici e diagrammi', 'Images, charts & diagrams')}</summary>
        <div className="setup-grid">
          {select(parse, p, 'image_strategy', tr('Strategia immagini', 'Image strategy'), {
            description: tr('Descrizione multimodale · default', 'Multimodal description · default'),
            description_ocr: tr('Descrizione + trascrizione testo', 'Description + OCR transcription'),
            ocr: tr('Solo trascrizione OCR', 'OCR transcription only'),
            caption: tr('Solo contesto testuale · nessun LLM', 'Text caption context only · no LLM'),
            regions: tr('Descrizioni separate per pannello/regione', 'Separate descriptions per panel/region'),
            skip: tr('Ignora immagini', 'Skip images'),
          })}
          {hasPdf &&
            select(parse, p, 'image_source', tr('Regioni da analizzare', 'Regions to analyze'), {
              auto: tr('Immagini e fallback diagrammi vettoriali', 'Images & vector diagram fallback'),
              embedded: tr('Solo immagini incorporate', 'Embedded images only'),
              page: tr('Intera pagina come figura', 'Whole page as figure'),
            })}
          {n(parse, p, 'image_context_chars', tr('Caratteri di contesto per immagine', 'Context chars per image'), 0, 5000)}
          {hasPdf && n(parse, p, 'min_image_area', tr('Area minima immagine nella pagina', 'Min image page area'), 0, 1, 0.01)}
        </div>
        <p>
          {tr(
            'Le descrizioni entrano nel chunking scelto, con riferimento all’immagine originale. Le modalità con modello analizzano anche assi, legende, frecce e relazioni; i contenuti generati sono marcati nella provenienza.',
            'Descriptions enter the selected chunking with provenance linked to the source image. Model modes inspect axes, legends, arrows, and relationships.',
          )}
        </p>
      </details>
      <details className="setup-details">
        <summary>{tr('Limiti, rendering e gestione degli errori', 'Limits, rendering & error handling')}</summary>
        <div className="setup-grid">
          {hasPdf && n(parse, p, 'max_pages', tr('Massimo pagine per PDF', 'Max pages per PDF'), 1, 300)}
          {hasPdf && n(parse, p, 'dpi', tr('Risoluzione rendering DPI', 'Rendering DPI resolution'), 72, 216)}
          {n(parse, p, 'max_image_side', tr('Lato massimo immagini in pixel', 'Max image side (px)'), 512, 3000)}
          {n(parse, p, 'max_output_tokens', tr('Token output per chiamata parsing', 'Output tokens per parsing call'), 256, 16384)}
          {select(parse, p, 'on_error', tr('Errori di parsing', 'Parsing errors'), {
            stop: tr('Interrompi e segnala', 'Stop and report'),
            skip: tr('Continua e segnala copertura parziale', 'Continue and flag partial coverage'),
          })}
          <label>
            {tr('Revisione cache parsing', 'Parsing cache revision')}
            <input
              aria-label={labelPrefix + tr('Revisione cache parsing', 'Parsing cache revision')}
              disabled={disabled}
              value={String(parse.cache_revision ?? 'pdf-elements-v1')}
              onChange={e => p('cache_revision', e.target.value)}
            />
          </label>
        </div>
      </details>
      <details className="advanced-drawer">
        <summary>{tr('Opzioni avanzate formati Office / Web / Vision', 'Advanced Office / Web / Vision options')}</summary>
        <div className="setup-grid">
          {n(parse, p, 'max_rows_per_sheet', tr('Massimo righe per foglio (XLSX/CSV)', 'Max rows per sheet (XLSX/CSV)'), 10, 100000)}
          <label className="setup-check">
            <input
              type="checkbox"
              aria-label={labelPrefix + tr('Includi note del relatore (PPTX)', 'Include speaker notes (PPTX)')}
              disabled={disabled}
              checked={Boolean(parse.include_speaker_notes ?? true)}
              onChange={e => p('include_speaker_notes', e.target.checked)}
            />
            {tr('Includi note del relatore (PPTX)', 'Include speaker notes (PPTX)')}
          </label>
          <label className="setup-check">
            <input
              type="checkbox"
              aria-label={labelPrefix + tr('Estrai immagini embedded (DOCX/PPTX)', 'Extract embedded images (DOCX/PPTX)')}
              disabled={disabled}
              checked={Boolean(parse.office_extract_images)}
              onChange={e => p('office_extract_images', e.target.checked)}
            />
            {tr('Estrai immagini embedded (DOCX/PPTX)', 'Extract embedded images (DOCX/PPTX)')}
          </label>
          <label>
            {tr('Tag HTML da escludere', 'HTML tags to exclude')}
            <StringListInput
              label={labelPrefix + tr('Tag HTML da escludere', 'HTML tags to exclude')}
              placeholder="script, style, nav, footer, aside, noscript"
              disabled={disabled}
              value={htmlExcludeTags}
              onChange={values => p('html_exclude_tags', values)}
            />
          </label>
          <label>
            {tr('Selettore CSS principale (HTML)', 'Main CSS selector (HTML)')}
            <input
              aria-label={labelPrefix + tr('Selettore CSS principale (HTML)', 'Main CSS selector (HTML)')}
              placeholder={tr('es. main, article, #content', 'e.g. main, article, #content')}
              disabled={disabled}
              value={String(parse.html_main_selector ?? '')}
              onChange={e => p('html_main_selector', e.target.value)}
            />
          </label>
          <label>
            {tr('Prompt personalizzato Vision', 'Custom Vision prompt')}
            <input
              aria-label={labelPrefix + tr('Prompt personalizzato Vision', 'Custom Vision prompt')}
              placeholder={tr('Istruzioni aggiuntive per immagini/diagrammi…', 'Additional instructions for images/diagrams…')}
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
