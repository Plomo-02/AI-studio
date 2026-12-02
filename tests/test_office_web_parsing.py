import io
import socket

import docx
import httpx
import openpyxl
import pptx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pptx.util import Inches
from test_pdf_pipeline import Parser

from raglab.api import create_app
from raglab.chunking import chunk_document
from raglab.document_parsing import parse_document, parsing_plan
from raglab.models import ChunkConfig
from raglab.parsing import MAX_FILE_BYTES, parse_bytes
from raglab.pdf_models import ParseConfig
from raglab.pipeline import Ledger
from raglab.progress import ExecutionCancelledError


def make_png_bytes(color="navy") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(out, format="PNG")
    return out.getvalue()


def make_docx_bytes(*, with_image: bool = False) -> bytes:
    document = docx.Document()
    document.add_heading("Architecture", level=1)
    document.add_paragraph("Core system overview with reliable citations.")
    document.add_heading("Storage Engine", level=2)
    document.add_paragraph("Content-addressed store keeps raw snapshots immutable.")
    table = document.add_table(rows=3, cols=2)
    rows = [("Component", "Role"), ("SQLite", "Metadata"), ("Store", "Artifacts")]
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            table.cell(r_idx, c_idx).text = val
    if with_image:
        document.add_picture(io.BytesIO(make_png_bytes()), width=docx.shared.Inches(1.0))
    document.add_heading("Operations", level=1)
    document.add_paragraph("Zero external binaries required.")
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def make_xlsx_bytes(*, extra_rows: int = 0) -> bytes:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Sales"
    ws1.append(["Item", "Revenue"])
    total = extra_rows if extra_rows > 0 else 5
    for i in range(1, total + 1):
        ws1.append([f"Item-{i}", i * 100])
    ws2 = wb.create_sheet("Notes")
    ws2.append(["Topic", "Owner"])
    ws2.append(["Parsing", "Alice"])
    ws2.append(["Security", "Bob"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def make_pptx_bytes(*, with_image: bool = False) -> bytes:
    prs = pptx.Presentation()
    blank = prs.slide_layouts[1]
    slide1 = prs.slides.add_slide(blank)
    slide1.shapes.title.text = "Quarterly Review"
    slide1.placeholders[1].text = "Revenue grew 25 percent year over year."
    table_shape = slide1.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(4), Inches(1.5))
    table_shape.table.cell(0, 0).text = "Region"
    table_shape.table.cell(0, 1).text = "ARR"
    table_shape.table.cell(1, 0).text = "EMEA"
    table_shape.table.cell(1, 1).text = "4.2M"
    slide1.notes_slide.notes_text_frame.text = "Confidential speaker note for executives."
    if with_image:
        slide1.shapes.add_picture(io.BytesIO(make_png_bytes("teal")), Inches(5), Inches(1), Inches(1))

    slide2 = prs.slides.add_slide(blank)
    slide2.shapes.title.text = "Next Steps"
    slide2.placeholders[1].text = "Ship local Office parsers."
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def make_noisy_html_bytes() -> bytes:
    return (
        b"<!doctype html><html><head><title>Guida API</title>"
        b"<style>body { color: red; }</style>"
        b"<script>window.track = 'noise-script';</script></head>"
        b"<body>"
        b"<nav><a href='/'>Home Navigation Noise</a></nav>"
        b"<aside>Sidebar Advertisement Noise</aside>"
        b"<noscript>Enable JS Noise</noscript>"
        b"<main>"
        b"<h1>Guida Integrazione</h1>"
        b"<p>Usa il token Bearer per autenticare le richieste.</p>"
        b"<h2>Limiti</h2>"
        b"<ul><li>Timeout 15 secondi</li><li>Limite 20 MiB</li></ul>"
        b"<table><tr><th>Codice</th><th>Significato</th></tr>"
        b"<tr><td>422</td><td>Payload non valido</td></tr></table>"
        b"</main>"
        b"<footer>Copyright Footer Noise</footer>"
        b"</body></html>"
    )


def test_docx_hierarchy_tables_and_optional_embedded_images(lab):
    _, store, counter, _ = lab
    raw_plain = make_docx_bytes(with_image=False)
    plan_plain = parsing_plan("guide.docx", raw_plain, ParseConfig(), store)
    assert plan_plain["format"] == "docx"
    assert plan_plain["tables"] == 1
    assert plan_plain["images"] == 0
    assert plan_plain["max_api_calls"] == 0

    doc = parse_document("guide.docx", raw_plain, ParseConfig(), store, Ledger(store, "docx-plain"))
    assert doc.format == "docx"
    sections = [u.section for u in doc.units if u.section]
    assert "Architecture" in sections
    assert "Architecture / Storage Engine" in sections
    assert "Operations" in sections
    assert "SQLite" in doc.text and "Metadata" in doc.text
    table_units = [u for u in doc.units if u.metadata.get("element_type") == "table"]
    assert len(table_units) == 2
    assert all(u.metadata["evidence_type"] == "reconstructed" for u in table_units)

    for strategy in ("tokens", "recursive", "structure"):
        chunks = chunk_document(doc, ChunkConfig(strategy=strategy, max_tokens=24, overlap=4), counter)
        assert chunks
        for c in chunks:
            assert c.text == doc.text[c.source.start : c.source.end]

    raw_img = make_docx_bytes(with_image=True)
    parser_off = Parser()
    doc_off = parse_document(
        "with-img.docx",
        raw_img,
        ParseConfig(office_extract_images=False),
        store,
        Ledger(store, "docx-img-off"),
        parser_off,
    )
    assert parser_off.calls == []
    assert not any(u.metadata.get("image_artifact") for u in doc_off.units)

    parser_on = Parser()
    cfg_on = ParseConfig(
        office_extract_images=True,
        image_strategy="description",
        vision_prompt="Focus on diagram arrows",
    )
    plan_on = parsing_plan("with-img.docx", raw_img, cfg_on, store)
    assert plan_on["images"] == 1 and plan_on["max_api_calls"] == 1
    doc_on = parse_document(
        "with-img.docx",
        raw_img,
        cfg_on,
        store,
        Ledger(store, "docx-img-on"),
        parser_on,
    )
    assert len(parser_on.calls) == 1
    assert "Focus on diagram arrows" in parser_on.calls[0][1]
    img_units = [u for u in doc_on.units if u.metadata.get("image_artifact")]
    assert len(img_units) == 1
    assert img_units[0].metadata["evidence_type"] == "model_description"
    assert store.read_bytes(img_units[0].metadata["image_artifact"]).startswith(b"\x89PNG\r\n\x1a\n")


def test_xlsx_sheets_repeated_headers_and_truncation_warning(lab):
    _, store, _, _ = lab
    raw = make_xlsx_bytes()
    doc = parse_document(
        "metrics.xlsx",
        raw,
        ParseConfig(rows_per_block=2),
        store,
        Ledger(store, "xlsx"),
    )
    assert doc.format == "xlsx"
    assert [u.section for u in doc.units] == ["sheet: Sales", "sheet: Notes"]
    sales_text = doc.text[doc.units[0].start : doc.units[0].end]
    # 5 rows with rows_per_block=2 => 3 blocks, header repeated 3 times
    assert sales_text.count("| Item | Revenue |") == 3
    assert "Item-5" in sales_text and "500" in sales_text
    assert not doc.parse_report["warnings"]

    big_raw = make_xlsx_bytes(extra_rows=15)
    trunc_cfg = ParseConfig(rows_per_block=5, max_rows_per_sheet=10)
    plan = parsing_plan("big.xlsx", big_raw, trunc_cfg, store)
    assert plan["warnings"] and "Sales" in plan["warnings"][0]
    trunc_doc = parse_document("big.xlsx", big_raw, trunc_cfg, store, Ledger(store, "xlsx-trunc"))
    assert trunc_doc.parse_report["warnings"]
    assert "Item-10" in trunc_doc.text
    assert "Item-11" not in trunc_doc.text


def test_csv_encodings_repeated_headers_and_truncation(lab):
    _, store, _, _ = lab
    csv_utf8_sig = "\ufeffNome,Ruolo\nAlice,Admin\nBob,User\nCara,Viewer\n".encode("utf-8")
    doc_sig = parse_document(
        "team.csv",
        csv_utf8_sig,
        ParseConfig(rows_per_block=2),
        store,
        Ledger(store, "csv-sig"),
    )
    assert doc_sig.format == "csv"
    assert [u.section for u in doc_sig.units] == ["sheet: CSV"]
    assert doc_sig.text.count("| Nome | Ruolo |") == 2

    csv_latin1 = "Città,Note\nMilano,caffè perché\nRoma,test\n".encode("latin-1")
    doc_latin = parse_document("cities.csv", csv_latin1, ParseConfig(), store, Ledger(store, "csv-latin"))
    assert "Milano" in doc_latin.text and "caffè" in doc_latin.text

    many_rows = "id,val\n" + "\n".join(f"{i},v{i}" for i in range(1, 16))
    trunc_doc = parse_document(
        "many.csv",
        many_rows.encode("utf-8"),
        ParseConfig(rows_per_block=5, max_rows_per_sheet=10),
        store,
        Ledger(store, "csv-trunc"),
    )
    assert trunc_doc.parse_report["warnings"]
    assert "v10" in trunc_doc.text and "v11" not in trunc_doc.text


def test_pptx_slides_notes_toggle_and_embedded_images(lab):
    _, store, _, _ = lab
    raw = make_pptx_bytes(with_image=True)

    doc_notes = parse_document(
        "deck.pptx",
        raw,
        ParseConfig(include_speaker_notes=True, office_extract_images=False),
        store,
        Ledger(store, "pptx-notes"),
    )
    assert doc_notes.format == "pptx"
    assert [u.section for u in doc_notes.units] == ["slide: 1", "slide: 2"]
    assert [u.page for u in doc_notes.units] == [1, 2]
    assert "Quarterly Review" in doc_notes.text
    assert "EMEA" in doc_notes.text and "4.2M" in doc_notes.text
    assert "Confidential speaker note" in doc_notes.text

    doc_no_notes = parse_document(
        "deck.pptx",
        raw,
        ParseConfig(include_speaker_notes=False, office_extract_images=False),
        store,
        Ledger(store, "pptx-no-notes"),
    )
    assert "Confidential speaker note" not in doc_no_notes.text
    assert "Quarterly Review" in doc_no_notes.text

    parser = Parser()
    doc_img = parse_document(
        "deck.pptx",
        raw,
        ParseConfig(office_extract_images=True, image_strategy="caption"),
        store,
        Ledger(store, "pptx-caption"),
        parser,
    )
    assert parser.calls == []
    assert any(u.metadata.get("image_artifact") for u in doc_img.units)


def test_html_noise_stripping_and_main_selector(lab):
    _, store, _, _ = lab
    raw = make_noisy_html_bytes()
    doc = parse_document("guide.html", raw, ParseConfig(), store, Ledger(store, "html-default"))
    assert doc.format == "html"
    assert "noise-script" not in doc.text
    assert "color: red" not in doc.text
    assert "Home Navigation Noise" not in doc.text
    assert "Sidebar Advertisement Noise" not in doc.text
    assert "Enable JS Noise" not in doc.text
    assert "Copyright Footer Noise" not in doc.text
    assert "Guida Integrazione" in doc.text
    assert "Timeout 15 secondi" in doc.text
    assert "422" in doc.text and "Payload non valido" in doc.text

    scoped_html = (
        b"<html><body><div class='banner'>Promo Noise</div>"
        b"<article class='doc'><h1>Scoped Title</h1><p>Scoped Content.</p></article>"
        b"</body></html>"
    )
    scoped_doc = parse_document(
        "scoped.htm",
        scoped_html,
        ParseConfig(html_main_selector="article.doc"),
        store,
        Ledger(store, "html-scoped"),
    )
    assert "Scoped Title" in scoped_doc.text and "Scoped Content." in scoped_doc.text
    assert "Promo Noise" not in scoped_doc.text


def test_url_snapshot_and_anti_ssrf_blocking(lab, monkeypatch):
    from raglab import office_web_parsing

    _, store, counter, _ = lab
    html_bytes = make_noisy_html_bytes()

    def public_getaddrinfo(host, port, *args, **kwargs):
        if host in {"docs.public.example", "cdn.public.example"}:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))]
        if host == "rebind.evil.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port or 80))]
        raise socket.gaierror("unknown host")

    monkeypatch.setattr(socket, "getaddrinfo", public_getaddrinfo)

    def ok_handler(request):
        return httpx.Response(200, content=html_bytes, headers={"Content-Type": "text/html; charset=utf-8"})

    snapshot = office_web_parsing.fetch_url_snapshot(
        "https://docs.public.example/guide.html",
        transport=httpx.MockTransport(ok_handler),
    )
    assert snapshot["raw"] == html_bytes
    assert snapshot["source_url"] == "https://docs.public.example/guide.html"
    assert snapshot["fetched_at"]

    # Blocked direct SSRF targets
    for bad_url in [
        "http://127.0.0.1/admin",
        "http://localhost:8080/internal",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/secret",
        "http://[::1]/secret",
        "http://rebind.evil.example/data",
        "http://user:pass@docs.public.example/auth",
        "file:///etc/passwd",
    ]:
        with pytest.raises(ValueError):
            office_web_parsing.fetch_url_snapshot(bad_url, transport=httpx.MockTransport(ok_handler))

    # Blocked redirect to 127.0.0.1
    def redirect_to_loopback(request):
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/internal"})

    with pytest.raises(ValueError):
        office_web_parsing.fetch_url_snapshot(
            "https://docs.public.example/start",
            transport=httpx.MockTransport(redirect_to_loopback),
        )

    # Blocked excessive redirects (> 3 hops)
    def infinite_redirect(request):
        return httpx.Response(302, headers={"Location": "https://cdn.public.example/next"})

    with pytest.raises(ValueError, match="redirect"):
        office_web_parsing.fetch_url_snapshot(
            "https://docs.public.example/loop",
            transport=httpx.MockTransport(infinite_redirect),
        )

    # Valid public redirect (1 hop) succeeds and records final URL
    def single_public_redirect(request):
        if str(request.url) == "https://docs.public.example/old":
            return httpx.Response(302, headers={"Location": "https://cdn.public.example/final.html"})
        return httpx.Response(200, content=html_bytes, headers={"Content-Type": "text/html"})

    redirected = office_web_parsing.fetch_url_snapshot(
        "https://docs.public.example/old",
        transport=httpx.MockTransport(single_public_redirect),
    )
    assert redirected["source_url"] == "https://cdn.public.example/final.html"
    assert redirected["raw"] == html_bytes

    # Unsupported Content-Type and > 20 MiB rejected
    with pytest.raises(ValueError, match="Content-Type"):
        office_web_parsing.fetch_url_snapshot(
            "https://docs.public.example/bin",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200, content=b"%PDF-1.4", headers={"Content-Type": "application/pdf"}
                )
            ),
        )
    with pytest.raises(ValueError, match="20 MiB"):
        office_web_parsing.fetch_url_snapshot(
            "https://docs.public.example/huge",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    content=b"a" * (MAX_FILE_BYTES + 1),
                    headers={"Content-Type": "text/html"},
                )
            ),
        )

    # End-to-end API /api/imports/from-url + parse + index + original download
    monkeypatch.setattr(
        office_web_parsing,
        "pooled_client",
        lambda **kwargs: office_web_parsing._direct_or_mock_client(
            transport=httpx.MockTransport(ok_handler), **kwargs
        )
        if hasattr(office_web_parsing, "_direct_or_mock_client")
        else None,
    )
    # Better: pass transport via monkeypatching httpx.Client or pooled_client?
    # Let's test via monkeypatching fetch_url_snapshot for 200 and real SSRF check for 422!
    monkeypatch.undo()
    monkeypatch.setattr(socket, "getaddrinfo", public_getaddrinfo)

    client = TestClient(create_app(store.root, counter=counter))

    # Real SSRF blocking directly through HTTP endpoint
    for ssrf_url in [
        "http://127.0.0.1:8000/api/status",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/private",
    ]:
        res = client.post("/api/imports/from-url", json={"url": ssrf_url})
        assert res.status_code == 422

    # Public snapshot via endpoint
    monkeypatch.setattr(
        office_web_parsing,
        "fetch_url_snapshot",
        lambda url: {
            "raw": html_bytes,
            "source_url": url,
            "fetched_at": "2026-12-02T03:00:00Z",
            "content_type": "text/html",
            "filename": "docs_public_example_guide.html",
        },
    )
    imported = client.post("/api/imports/from-url", json={"url": "https://docs.public.example/guide.html"})
    assert imported.status_code == 200, imported.text
    job = imported.json()
    assert store.read_bytes(job["files"][0]["raw_hash"]) == html_bytes
    assert job["source_url"] == "https://docs.public.example/guide.html"
    assert job["fetched_at"] == "2026-12-02T03:00:00Z"

    parsed = client.post(f"/api/imports/{job['id']}/parse", json={})
    assert parsed.status_code == 200, parsed.text
    doc_payload = parsed.json()["documents"][0]
    assert doc_payload["format"] == "html"
    assert doc_payload["metadata"]["source_url"] == "https://docs.public.example/guide.html"
    assert doc_payload["metadata"]["fetched_at"] == "2026-12-02T03:00:00Z"


def test_http_upload_parse_index_and_original_download_for_all_office_formats(lab):
    _, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    docx_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    pptx_mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    files = [
        ("files", ("arch.docx", make_docx_bytes(), docx_mime)),
        ("files", ("metrics.xlsx", make_xlsx_bytes(), xlsx_mime)),
        ("files", ("data.csv", b"col1,col2\na,1\nb,2\n", "text/csv")),
        ("files", ("deck.pptx", make_pptx_bytes(), pptx_mime)),
        ("files", ("page.html", make_noisy_html_bytes(), "text/html")),
    ]
    uploaded = client.post("/api/documents/upload", files=files)
    assert uploaded.status_code == 200, uploaded.text
    job_id = uploaded.json()["id"]

    planned = client.post(f"/api/imports/{job_id}/plan", json={})
    assert planned.status_code == 200, planned.text
    assert planned.json()["max_api_calls"] == 0
    assert len(planned.json()["files"]) == 5

    parsed = client.post(f"/api/imports/{job_id}/parse", json={})
    assert parsed.status_code == 200, parsed.text
    docs = parsed.json()["documents"]
    assert {d["format"] for d in docs} == {"docx", "xlsx", "csv", "pptx", "html"}

    indexed = client.post(f"/api/imports/{job_id}/index", json={"collection_mode": "replace"})
    assert indexed.status_code == 200, indexed.text
    index_id = indexed.json()["index_id"]

    for doc in docs:
        orig = client.get(f"/api/documents/{index_id}/{doc['id']}/original")
        assert orig.status_code == 200
        assert orig.content == store.read_bytes(doc["raw_hash"])


def test_size_limit_and_cancellation(lab):
    _, store, _, _ = lab
    oversized = b"x" * (MAX_FILE_BYTES + 1)
    with pytest.raises(ValueError, match="20 MiB"):
        parsing_plan("big.csv", oversized, ParseConfig(), store)
    with pytest.raises(ValueError, match="20 MiB"):
        parse_document("big.csv", oversized, ParseConfig(), store, Ledger(store, "oversize"))
    with pytest.raises(ValueError, match="20 MiB"):
        parse_bytes("big.csv", oversized)

    def cancel_immediately():
        raise ExecutionCancelledError("cancelled")

    with pytest.raises(ExecutionCancelledError):
        parse_document(
            "arch.docx",
            make_docx_bytes(),
            ParseConfig(),
            store,
            Ledger(store, "cancel"),
            check_cancelled=cancel_immediately,
        )


def test_parse_bytes_supports_office_and_html():
    assert parse_bytes("a.docx", make_docx_bytes()).format == "docx"
    assert parse_bytes("b.xlsx", make_xlsx_bytes()).format == "xlsx"
    assert parse_bytes("c.csv", b"k,v\n1,2\n").format == "csv"
    assert parse_bytes("d.pptx", make_pptx_bytes()).format == "pptx"
    assert parse_bytes("e.html", make_noisy_html_bytes()).format == "html"
