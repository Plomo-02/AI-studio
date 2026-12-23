import io
import json

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from raglab.chunking import chunk_document
from raglab.document_parsing import parse_document, parsing_plan
from raglab.embeddings import EmbeddingConfig, OpenRouterEmbedder, chunk_input, prepare_vectors
from raglab.generation import GenerationError
from raglab.models import ChunkConfig
from raglab.pdf_ai import OpenRouterParser
from raglab.pdf_models import Element, ParseConfig, adapt_output, table_blocks
from raglab.pipeline import Ledger


def example_pdf():
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    image = DecodedStreamObject()
    image.set_data(bytes([60, 140, 90]) * (32 * 32))
    image.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(32),
            NameObject("/Height"): NumberObject(32),
            NameObject("/BitsPerComponent"): NumberObject(8),
            NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
        }
    )
    image_ref = writer._add_object(image)
    for number in range(2):
        page = writer.add_blank_page(612, 792)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref}),
                NameObject("/XObject"): DictionaryObject({NameObject("/Im"): image_ref}),
            }
        )
        stream = DecodedStreamObject()
        if number == 0:
            commands = (
                "BT /F1 12 Tf 40 750 Td (Documento personale con tabella prezzi e figura di esempio.) Tj ET\n"
            )
            for y in [700, 670, 640, 610]:
                commands += f"40 {y} m 380 {y} l S\n"
            for x in [40, 210, 380]:
                commands += f"{x} 610 m {x} 700 l S\n"
            for x, y, text in [
                (50, 680, "Prodotto"),
                (220, 680, "Prezzo"),
                (50, 650, "Alpha"),
                (220, 650, "10"),
                (50, 620, "Beta"),
                (220, 620, "20"),
            ]:
                commands += f"BT /F1 12 Tf {x} {y} Td ({text}) Tj ET\n"
            commands += "q 160 0 0 100 40 430 cm /Im Do Q"
        else:
            commands = "q 500 0 0 700 40 40 cm /Im Do Q"
        stream.set_data(commands.encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class Parser:
    def __init__(self):
        self.calls = []

    def parse(self, raw, mime, task, context, ledger):
        self.calls.append((mime, task))
        values = [
            Element(
                kind="image",
                text="Descrizione: un riquadro verde con trend e relazioni.",
                evidence_type="model_description",
                model="test/vision",
            )
        ]
        if "Extract all" in task:
            values = [
                Element(
                    kind="ocr",
                    text="Pagina scansita: contenuto letto dal modello OCR.",
                    evidence_type="model_ocr",
                    model="test/vision",
                )
            ]
        return ledger.call(
            "document_parse",
            100,
            lambda: (
                (values, ledger.store.put_json({"test_output": task})),
                {"requests_attempted": 1, "cost": 0.001},
            ),
        )[0]


@pytest.mark.parametrize(
    "strategy", ["markdown", "header_rows", "key_value", "json", "html", "dual", "plain"]
)
def test_table_representations_preserve_headers_values_and_duplicate_columns(strategy):
    blocks = table_blocks(
        [["Prodotto", "Prezzo", "Prezzo"], ["Alpha", "10", "20"]], ParseConfig(table_strategy=strategy)
    )
    rendered = "\n".join(blocks)
    assert "Alpha" in rendered and "10" in rendered and "20" in rendered
    if strategy != "plain":
        assert "Prezzo [2]" in rendered and "Prezzo [3]" in rendered


def test_multilevel_headers_explicit_headers_and_invalid_count():
    rows = [["Costo", "Durata"], ["Euro", "Giorni"], ["10", "20"]]
    rendered = table_blocks(rows, ParseConfig(header_rows=2))[0]
    assert "Costo / Euro: 10" in rendered and "Durata / Giorni: 20" in rendered
    with pytest.raises(ValueError, match="intestazioni"):
        table_blocks(rows, ParseConfig(header_policy="explicit", explicit_headers=("Only one",)))


def test_pdf_tables_figures_ocr_cache_and_all_chunkers_keep_provenance(lab):
    _, store, counter, _ = lab
    raw, parser = example_pdf(), Parser()
    config = ParseConfig(table_detection="lines")
    plan = parsing_plan("personal.pdf", raw, config, store)
    assert plan["tables"] == 1 and plan["max_api_calls"] == 2
    ledger = Ledger(store, "pdf-test", 10, 10000)
    document = parse_document("personal.pdf", raw, config, store, ledger, parser)
    assert "Prodotto: Alpha" in document.text and "Prezzo: 10" in document.text
    assert "un riquadro verde" in document.text and "Pagina scansita" in document.text
    assert document.parse_report["complete"] and len(parser.calls) == 2
    visual = next(u for u in document.units if u.metadata.get("image_artifact"))
    assert store.read_bytes(visual.metadata["image_artifact"]).startswith(b"\x89PNG")
    for strategy in [
        "tokens",
        "characters",
        "sentences",
        "paragraphs",
        "recursive",
        "structure",
        "code",
        "parent_child",
        "sentence_window",
    ]:
        chunks = chunk_document(document, ChunkConfig(strategy=strategy, max_tokens=32, overlap=4), counter)
        assert all(c.text == document.text[c.source.start : c.source.end] for c in chunks)
        assert any(c.metadata.get("evidence_type") == "model_description" for c in chunks)
        assert all(c.page in {1, 2} for c in chunks)
    cached = parse_document("personal.pdf", raw, config, store, ledger, parser)
    assert cached.id == document.id and len(parser.calls) == 2
    assert ledger.summary()["requests_attempted"] == 2


def test_text_only_scan_coverage_and_skipped_parser_errors_are_visible(lab):
    _, store, _, _ = lab
    config = ParseConfig(ocr="off", image_strategy="skip", table_detection="none", mode="text")
    document = parse_document("text.pdf", example_pdf(), config, store, Ledger(store, "plain"))
    assert not document.parse_report["complete"] and document.parse_report["pages"][1]["status"] == "empty"
    assert document.parse_report["warnings"]

    class Broken(Parser):
        def parse(self, *args):
            raise GenerationError("test failure")

    partial = parse_document(
        "partial.pdf",
        example_pdf(),
        ParseConfig(on_error="skip", table_detection="lines"),
        store,
        Ledger(store, "partial"),
        Broken(),
    )
    assert not partial.parse_report["complete"] and partial.parse_report["warnings"]
    with pytest.raises(GenerationError):
        parse_document(
            "stop.pdf",
            example_pdf(),
            ParseConfig(table_detection="lines"),
            store,
            Ledger(store, "stop"),
            Broken(),
        )


@pytest.mark.parametrize(
    "content,adapter",
    [
        (json.dumps({"elements": [{"kind": "table", "rows": [["A", "B"], ["1", "2"]]}]}), "json"),
        ('```json\n{"elements":[{"type":"figure","description":"A chart"}]}\n```', "json"),
        ('{"pages":[{"markdown":"# OCR text"}]}', "json"),
        ("# Text", "markdown"),
        ("Free text", "auto"),
    ],
)
def test_output_adapters_normalize_schemas(content, adapter):
    assert adapt_output(content, adapter)


def test_array_wrapped_schema_and_empty_page_are_supported():
    values = adapt_output('[{"elements":[{"kind":"image","text":"Green background"}]}]', "json")
    assert values[0].kind == "image"
    assert adapt_output('{"elements":[]}', "json") == []


def test_markdown_tables_are_reconstructed_before_user_strategy_is_applied():
    elements = adapt_output("# Prezzi\n\n| Prodotto | Euro |\n| --- | --- |\n| Alpha | 10 |", "markdown")
    table = next(e for e in elements if e.kind == "table")
    assert "Prodotto: Alpha" in table_blocks(table.rows, ParseConfig())[0]
    with pytest.raises(ValueError, match="fields"):
        adapt_output('[{"unknown":"invalid"}]', "json")


def test_invalid_or_truncated_remote_output_keeps_cost_and_validates_provenance(lab, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-private-parser-key")
    _, store, _, _ = lab

    def respond(request):
        payload = json.loads(request.content)
        assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
        assert payload["messages"][1]["content"][1]["type"] == "image_url"
        return httpx.Response(
            200,
            json={
                "model": "test/vision",
                "usage": {"cost": 0.001},
                "choices": [{"finish_reason": "stop", "message": {"content": '{"bad":"shape"}'}}],
            },
        )

    parser = OpenRouterParser(ParseConfig(model="test/vision"), httpx.MockTransport(respond))
    ledger = Ledger(store, "invalid-parser", 2, 100000)
    with pytest.raises(GenerationError):
        parser.parse(b"test-image", "image/png", "Describe", "", ledger)
    assert ledger.summary()["cost_reported_usd"] == 0.001
    assert "test-private-parser-key" not in json.dumps(ledger.summary())
    with pytest.raises(ValueError):
        adapt_output('{"elements":[{"kind":"table","rows":"invalid"}]}', "json")


def test_multimodal_embeddings_use_image_and_text_with_separate_cache(lab, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-embedding-key")
    index, store, _, _ = lab
    artifact = store.put_bytes(b"test-image-bytes")
    chunks = tuple(
        c.model_copy(update={"metadata": {**c.metadata, **({"image_artifact": artifact} if i == 0 else {})}})
        for i, c in enumerate(index.chunks)
    )
    index = index.model_copy(update={"chunks": chunks})
    seen = []

    def respond(request):
        payload = json.loads(request.content)
        seen.append(payload)
        return httpx.Response(
            200,
            json={
                "model": "multimodal",
                "data": [{"index": i, "embedding": [1.0, 0.0, 0.0]} for i in range(len(payload["input"]))],
                "usage": {"cost": 0.001},
            },
        )

    config = EmbeddingConfig(
        model="test/multimodal", dimensions=3, provider="", query_template="{}", multimodal_mode="joint"
    )
    embedder = OpenRouterEmbedder(config, transport=httpx.MockTransport(respond))
    prepared = prepare_vectors(index, store, embedder)
    assert prepared["dimensions"] == 3
    assert seen[0]["input"][0]["content"][1]["type"] == "image_url"
    assert seen[0]["input"][0]["content"][0]["text"] == chunks[0].text
    assert (
        chunk_input(chunks[0], store, config.model_copy(update={"multimodal_mode": "text"})) == chunks[0].text
    )
    assert config.semantic_hash() != config.model_copy(update={"multimodal_mode": "image"}).semantic_hash()
