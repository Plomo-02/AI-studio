import io

import pytest
from pydantic import ValidationError
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from raglab.chunking import chunk_document
from raglab.models import ChunkConfig
from raglab.parsing import parse_bytes
from raglab.service import load_counter


def make_pdf(texts):
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 40 720 Td ({text}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def test_markdown_canonical_offsets_and_immutable_versions(counter):
    document = parse_bytes("guide.md", "# Titolo\r\nCittà café.\r\n## Due\r\nAltri dati.".encode())
    chunks = chunk_document(document, ChunkConfig(max_tokens=8, overlap=2), counter)
    assert "\r" not in document.text
    assert chunks
    for chunk in chunks:
        assert chunk.text == document.text[chunk.source.start : chunk.source.end]
        assert chunk.token_count <= 8
    assert parse_bytes("guide.md", b"changed").id != document.id


def test_pdf_keeps_page_numbers_and_rejects_empty_pdf(counter):
    document = parse_bytes("pages.pdf", make_pdf(["First page evidence", "Second page evidence"]))
    chunks = chunk_document(document, ChunkConfig(max_tokens=8, overlap=2), counter)
    assert {c.page for c in chunks} == {1, 2}
    assert "First page" in document.text
    for chunk in chunks:
        assert chunk.text == document.text[chunk.source.start : chunk.source.end]
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = io.BytesIO()
    writer.write(output)
    with pytest.raises(ValueError, match="No extractable text"):
        parse_bytes("scan.pdf", output.getvalue())


def test_unsupported_and_encrypted_documents():
    with pytest.raises(ValueError, match="Unsupported format"):
        parse_bytes("file.exe", b"abc")
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret")
    output = io.BytesIO()
    writer.write(output)
    with pytest.raises(ValueError, match="encrypted"):
        parse_bytes("encrypted.pdf", output.getvalue())


def test_overlap_validation():
    with pytest.raises(ValidationError):
        ChunkConfig(max_tokens=8, overlap=8)


def test_markdown_hierarchy_ignores_headings_inside_code():
    raw = b"# Root\nText\n```python\n# Code comment\n```\n## Child\nEvidence\n"
    document = parse_bytes("sections.md", raw)
    assert [u.section for u in document.units] == ["Root", "Root / Child"]


def test_real_e5_respects_unicode_offsets_and_total_limit(real_tokenizer_dir):
    counter = load_counter(real_tokenizer_dir)
    text = "Città, perché? 日本語 中文 🐈 e\u0301. HTTPException(status_code=404).\n" * 200
    document = parse_bytes("unicode.md", text.encode())
    chunks = chunk_document(document, ChunkConfig(), counter)
    assert len(chunks) > 3
    assert all(c.token_count <= 384 and c.embedding_input_tokens <= 512 for c in chunks)
    covered = set()
    for chunk in chunks:
        assert chunk.text == text[chunk.source.start : chunk.source.end]
        covered.update(range(chunk.source.start, chunk.source.end))
    assert all(i in covered for i, char in enumerate(text) if not char.isspace())
