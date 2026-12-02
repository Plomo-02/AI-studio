from __future__ import annotations

from pathlib import Path

from tokenizers import Tokenizer

from raglab.models import Chunk, ChunkConfig, Document, SourceRange, digest


class TokenCounter:
    """Tokenizer E5 locale; nessun download implicito durante una run."""

    def __init__(self, path: Path):
        if not path.is_file():
            raise ValueError("Tokenizer mancante: eseguire raglab prepare")
        self.file_hash = digest(path.read_bytes())
        self.tokenizer = Tokenizer.from_file(str(path))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()

    def count(self, text: str, *, special: bool = False) -> int:
        return len(self.tokenizer.encode(text, add_special_tokens=special).ids)


def resolve_max_embedding_tokens(max_embedding_tokens: int | None = None, embedder=None) -> int:
    """Resolve and validate the active embedding token limit (default 512 for E5 compatibility)."""
    limit = max_embedding_tokens
    if limit is None and embedder is not None:
        limit = getattr(getattr(embedder, "config", None), "max_embedding_tokens", None)
    if limit is None:
        return 512
    if type(limit) is not int or not 64 <= limit <= 32768:
        raise ValueError("max_embedding_tokens deve essere un intero tra 64 e 32768")
    return limit


def chunk_document(
    document: Document,
    config: ChunkConfig,
    counter: TokenCounter,
    *,
    store=None,
    embedder=None,
    audit=None,
    budget=None,
    max_embedding_tokens: int | None = None,
) -> list[Chunk]:
    embed_limit = resolve_max_embedding_tokens(max_embedding_tokens, embedder)
    if config.strategy != "tokens":
        from raglab.splitters import split_document

        return split_document(
            document,
            config,
            counter,
            store=store,
            embedder=embedder,
            audit=audit,
            budget=budget,
            max_embedding_tokens=embed_limit,
        )
    chunks = []
    # PDF: non attraversare pagine. Markdown: finestre a token, sezioni solo come metadati.
    regions = (
        document.units
        if document.format == "pdf" or document.parse_report.get("element_boundaries")
        else [None]
    )
    for unit in regions:
        base = unit.start if unit else 0
        text = document.text[base : unit.end] if unit else document.text
        offsets = counter.tokenizer.encode(text, add_special_tokens=False).offsets
        i = 0
        while i < len(offsets):
            j = min(i + config.max_tokens, len(offsets))
            # Alcuni tokenizer producono più token con lo stesso offset Unicode.
            # Espandere il confine sinistro evita di perdere caratteri.
            start = offsets[i][0]
            while j > i:
                end = offsets[j - 1][1]
                piece = text[start:end]
                token_count = counter.count(piece)
                embedding_count = counter.count("passage: " + piece, special=True)
                if token_count <= config.max_tokens and embedding_count <= embed_limit:
                    break
                j -= 1
            if j <= i:
                raise ValueError("Un singolo carattere supera il budget del chunk")
            if piece.strip():
                absolute_start, absolute_end = base + start, base + end
                section_unit = next((u for u in document.units if u.start <= absolute_start < u.end), None)
                source = SourceRange(document_id=document.id, start=absolute_start, end=absolute_end)
                chunks.append(
                    Chunk(
                        id=digest(
                            {
                                "source": source.model_dump(),
                                "config": config.effective_parameters(),
                                "tokenizer": counter.file_hash,
                                "version": "token-window-v1",
                            }
                        ),
                        source=source,
                        text=piece,
                        token_count=token_count,
                        embedding_input_tokens=embedding_count,
                        page=unit.page if unit else None,
                        section=section_unit.section if section_unit else None,
                        metadata={
                            **document.metadata,
                            **(section_unit.metadata if section_unit else {}),
                            "name": document.name,
                            "format": document.format,
                        },
                    )
                )
            if j == len(offsets):
                break
            next_i = max(i + 1, j - config.overlap)
            # Se il confine cade in una codepoint condivisa, tenerla nella finestra successiva.
            while next_i > i + 1 and offsets[next_i][0] == offsets[next_i - 1][0]:
                next_i -= 1
            i = next_i
    return chunks
