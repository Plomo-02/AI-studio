from __future__ import annotations

from html import escape
from pathlib import Path

from raglab.i18n import get_locale, tr
from raglab.models import IndexSnapshot
from raglab.storage import Store

STYLE = """body{font:16px system-ui;max-width:1000px;margin:40px auto;padding:0 24px;color:#17212b}
pre{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.5;background:#f4f6f8;padding:20px}
mark{background:#ffeb9a}a{color:#075eb0}li{margin:12px 0}small{color:#52606d}"""


def page(title: str, body: str) -> str:
    return (
        f'<!doctype html><html lang="{get_locale()}"><meta charset="utf-8">'
        f"<title>{escape(title)}</title><style>{STYLE}</style><body>{body}</body></html>"
    )


def export_html(store: Store, index: IndexSnapshot | None, report: dict) -> Path:
    run_id = report["run_id"]
    root = store.root / "runs" / run_id
    root.mkdir(parents=True, exist_ok=True)
    documents = {document.id: document for document in index.documents} if index is not None else {}
    links = []
    for citation in report.get("context_citations", []):
        source = citation["source"]
        if source["document_id"] not in documents:
            continue
        document = documents[source["document_id"]]
        label = citation["label"]
        # Dati e risposte non vengono mai interpolati come HTML attivo.
        suffix_map = {
            "pdf": ".pdf",
            "markdown": ".md",
            "docx": ".docx",
            "xlsx": ".xlsx",
            "csv": ".csv",
            "pptx": ".pptx",
            "html": ".html",
        }
        raw_path = root / f"{label}{suffix_map.get(document.format, '.md')}"
        raw_path.write_bytes(store.read_bytes(document.raw_hash))
        before = escape(document.text[: source["start"]])
        selected = escape(document.text[source["start"] : source["end"]])
        after = escape(document.text[source["end"] :])
        source_body = (
            f"<h1>{escape(document.name)}</h1><p>{escape(document.id)}</p>"
            f"<p>{tr('Intervallo', 'Range')} [{source['start']}, {source['end']}); "
            f"{tr('pagina', 'page')} {citation.get('page') or '—'}</p>"
            f'<p><a href="{raw_path.name}">'
            f"{tr('File originale della versione usata', 'Original file for the used version')}</a></p>"
            f'<pre>{before}<mark id="evidence">{selected}</mark>{after}</pre>'
        )
        (root / f"{label}.html").write_text(page(document.name, source_body), encoding="utf-8")
        links.append(
            f'<li><a href="{run_id}/{label}.html#evidence">{label}: {escape(document.name)}</a>'
            f" — {tr('pagina', 'page')} {citation.get('page') or '—'}</li>"
        )
    answer = report.get("answer")
    answer_text = answer["text"] if answer else tr("Generazione non eseguita", "Generation not executed")
    cited = ", ".join(c["label"] for c in answer.get("citations", [])) if answer else "—"
    body = (
        f"<h1>{escape(report['question'])}</h1>"
        f"<p>{tr('Stato', 'Status')}: {escape(report['status'])}</p>"
        f"<pre>{escape(answer_text)}</pre>"
        f"<p>{tr('Fonti citate', 'Cited sources')}: {escape(cited)}</p>"
        f"<p>{escape(report.get('error', ''))}</p>"
        f"<h2>{tr('Contesto recuperato', 'Retrieved context')}</h2><ul>{''.join(links)}</ul>"
        f'<p><a href="{run_id}.json">'
        f"{tr('Trace e configurazione JSON', 'Trace and configuration JSON')}</a></p>"
    )
    output = store.root / "runs" / f"{run_id}.html"
    output.write_text(page("AI Studio — " + run_id, body), encoding="utf-8")
    return output
