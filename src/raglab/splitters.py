"""Splitter con intervalli nel testo canonico; nessuna riscrittura dei documenti."""

from __future__ import annotations

import ast
import re

import numpy as np

from raglab.models import Chunk, ChunkConfig, Document, SourceRange, digest

VERSION = "source-splitters-v1"


def regions(document):
    return (
        [(u.start, u.end) for u in document.units]
        if document.format == "pdf" or document.parse_report.get("element_boundaries")
        else [(0, len(document.text))]
    )


def trim(text, span):
    a, b = span
    while a < b and text[a].isspace():
        a += 1
    while b > a and text[b - 1].isspace():
        b -= 1
    return (a, b)


def divide(text, span, pattern):
    a, b = span
    cuts = [a] + [a + m.end() for m in re.finditer(pattern, text[a:b])] + [b]
    return [s for x, y in zip(cuts, cuts[1:], strict=False) if (s := trim(text, (x, y)))[0] < s[1]]


def sentences(text, span):
    # Euristica Unicode e multilingue; abbreviazioni e prosa estratta da PDF restano ambigue.
    return divide(text, span, r'[.!?。！？]+["\u201d\u2019\')\]]*(?:[ \t]+|\n+|$)|\n[ \t]*\n+')


def bounded(text, span, counter, limit, overlap=0, embedding=True, max_embedding_tokens=512):
    """Fallback a token che conserva offset Unicode e copertura dei caratteri."""
    a, b = trim(text, span)
    if a >= b:
        return []
    offsets = counter.tokenizer.encode(text[a:b], add_special_tokens=False).offsets
    result, i = [], 0
    while i < len(offsets):
        j = min(i + limit, len(offsets))
        start = a + offsets[i][0]
        while j > i:
            end = a + offsets[j - 1][1]
            piece = text[start:end]
            if counter.count(piece) <= limit and (
                not embedding or counter.count("passage: " + piece, special=True) <= max_embedding_tokens
            ):
                break
            j -= 1
        if j <= i:
            raise ValueError("Un carattere supera il budget del chunk")
        if piece.strip():
            result.append((start, end))
        if j == len(offsets):
            break
        next_i = max(i + 1, j - overlap)
        while next_i > i + 1 and offsets[next_i][0] == offsets[next_i - 1][0]:
            next_i -= 1
        i = next_i
    return result


def fits(text, span, counter, limit, embedding=True, max_embedding_tokens=512):
    value = text[span[0] : span[1]]
    return counter.count(value) <= limit and (
        not embedding or counter.count("passage: " + value, special=True) <= max_embedding_tokens
    )


def pack(text, units, counter, limit, overlap=0, embedding=True, max_embedding_tokens=512):
    atoms = [
        s
        for unit in units
        for s in bounded(
            text, unit, counter, limit, embedding=embedding, max_embedding_tokens=max_embedding_tokens
        )
    ]
    result, current = [], []
    for unit in atoms:
        if current and not fits(
            text,
            (current[0][0], unit[1]),
            counter,
            limit,
            embedding,
            max_embedding_tokens=max_embedding_tokens,
        ):
            result.append((current[0][0], current[-1][1]))
            tail = []
            for previous in reversed(current):
                if counter.count(text[previous[0] : current[-1][1]]) > overlap:
                    break
                tail.insert(0, previous)
            current = tail
            while current and not fits(
                text,
                (current[0][0], unit[1]),
                counter,
                limit,
                embedding,
                max_embedding_tokens=max_embedding_tokens,
            ):
                current.pop(0)
        current.append(unit)
    if current:
        result.append((current[0][0], current[-1][1]))
    return result


def recursive(text, span, counter, limit, overlap=0, embedding=True, depth=0, max_embedding_tokens=512):
    span = trim(text, span)
    if span[0] >= span[1]:
        return []
    if fits(text, span, counter, limit, embedding, max_embedding_tokens=max_embedding_tokens):
        return [span]
    separators = [r"\n[ \t]*\n+", r"\n", r"[.!?。！？]+\s+", r"\s+"]
    if depth == len(separators):
        return bounded(
            text, span, counter, limit, overlap, embedding, max_embedding_tokens=max_embedding_tokens
        )
    parts = divide(text, span, separators[depth])
    atoms = [
        s
        for part in parts
        for s in recursive(
            text,
            part,
            counter,
            limit,
            0,
            embedding,
            depth + 1,
            max_embedding_tokens=max_embedding_tokens,
        )
    ]
    return pack(text, atoms, counter, limit, overlap, embedding, max_embedding_tokens=max_embedding_tokens)


def markdown_blocks(text, span, code=False):
    """Blocchi Markdown: fence, liste, tabelle e paragrafi; AST Python opzionale."""
    a, b = span
    lines = text[a:b].splitlines(keepends=True)
    blocks, start, offset, fence, fence_start, language = [], a, a, None, None, ""
    for line in lines:
        marker = re.match(r"\s*(`{3,}|~{3,})(.*)", line)
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                end = offset + len(line)
                if code and language in {"python", "py", "python3"}:
                    body_start = fence_start
                    body = text[body_start:offset]
                    try:
                        tree = ast.parse(body)
                        starts = []
                        line_offsets = [0]
                        for body_line in body.splitlines(keepends=True):
                            line_offsets.append(line_offsets[-1] + len(body_line))
                        definitions = [
                            n
                            for n in tree.body
                            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                        ]
                        for node in definitions[1:]:
                            first = min(
                                [node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]
                            )
                            starts.append(body_start + line_offsets[first - 1])
                        cuts = sorted(set([start, *starts, end]))
                        blocks.extend(
                            (x, y) for x, y in zip(cuts, cuts[1:], strict=False) if text[x:y].strip()
                        )
                    except SyntaxError:
                        blocks.append((start, end))
                else:
                    blocks.append((start, end))
                start, fence = end, None
            offset += len(line)
            continue
        if marker:
            if text[start:offset].strip():
                blocks.append(trim(text, (start, offset)))
            start, fence, fence_start, language = (
                offset,
                marker[1],
                offset + len(line),
                marker[2].strip().casefold(),
            )
        elif not line.strip():
            if text[start:offset].strip():
                blocks.append(trim(text, (start, offset)))
            start = offset + len(line)
        offset += len(line)
    if text[start:b].strip():
        blocks.append(trim(text, (start, b)))
    return blocks


def semantic_units(document, config, counter, max_embedding_tokens=512):
    result = []
    for region in regions(document):
        atomic = [
            s
            for sentence in sentences(document.text, region)
            for s in bounded(
                document.text, sentence, counter, config.max_tokens, max_embedding_tokens=max_embedding_tokens
            )
        ]
        groups, current = [], None
        for unit in atomic:
            if current and (
                counter.count(document.text[current[0] : current[1]]) >= config.semantic_min_tokens
                or not fits(
                    document.text,
                    (current[0], unit[1]),
                    counter,
                    config.max_tokens,
                    max_embedding_tokens=max_embedding_tokens,
                )
            ):
                groups.append(current)
                current = None
            current = (current[0], unit[1]) if current else unit
        if current:
            groups.append(current)
        buffered = []
        for i, _unit in enumerate(groups):
            left = groups[max(0, i - config.semantic_buffer)][0]
            right = groups[min(len(groups) - 1, i + config.semantic_buffer)][1]
            buffered.append(document.text[left:right])
        result.append((groups, buffered))
    return result


def split_document(
    document: Document,
    config: ChunkConfig,
    counter,
    *,
    store=None,
    embedder=None,
    audit=None,
    budget=None,
    max_embedding_tokens: int | None = None,
):
    from raglab.chunking import resolve_max_embedding_tokens

    embed_limit = resolve_max_embedding_tokens(max_embedding_tokens, embedder)
    text, entries = document.text, []
    strategy = config.strategy
    for region in regions(document):
        if strategy == "semantic":
            break
        if strategy == "tokens":
            raise ValueError("Usare il chunker token originale")
        if strategy == "characters":
            a, end = region
            spans = []
            while a < end:
                b = min(a + config.character_size, end)
                spans.extend(
                    bounded(
                        text,
                        (a, b),
                        counter,
                        config.max_tokens,
                        config.overlap,
                        max_embedding_tokens=embed_limit,
                    )
                )
                if b == end:
                    break
                offsets = counter.tokenizer.encode(text[a:b], add_special_tokens=False).offsets
                step = (
                    offsets[max(0, len(offsets) - config.overlap)][0] if config.overlap and offsets else b - a
                )
                a += max(1, step)
        elif strategy in {"sentences", "paragraphs"}:
            units = (
                sentences(text, region) if strategy == "sentences" else divide(text, region, r"\n[ \t]*\n+")
            )
            spans = pack(
                text, units, counter, config.max_tokens, config.overlap, max_embedding_tokens=embed_limit
            )
        elif strategy == "recursive":
            spans = recursive(
                text, region, counter, config.max_tokens, config.overlap, max_embedding_tokens=embed_limit
            )
        elif strategy in {"structure", "code", "parent_child"}:
            sections = (
                [
                    (max(region[0], u.start), min(region[1], u.end))
                    for u in document.units
                    if u.start < region[1] and u.end > region[0]
                ]
                if document.format == "markdown"
                else [region]
            )
            spans = []
            for section in sections:
                blocks = markdown_blocks(text, section, code=strategy == "code")
                if strategy == "parent_child":
                    parents = pack(
                        text,
                        blocks,
                        counter,
                        config.parent_tokens,
                        embedding=False,
                        max_embedding_tokens=embed_limit,
                    )
                    for parent in parents:
                        parent_id = digest({"document": document.id, "span": parent, "version": VERSION})
                        for child in recursive(
                            text,
                            parent,
                            counter,
                            config.max_tokens,
                            config.overlap,
                            max_embedding_tokens=embed_limit,
                        ):
                            entries.append((child, parent, parent_id, "parent"))
                elif strategy == "code":
                    # Non riunire funzioni/blocchi distinti dopo la separazione AST.
                    spans.extend(
                        s
                        for block in blocks
                        for s in recursive(
                            text,
                            block,
                            counter,
                            config.max_tokens,
                            config.overlap,
                            max_embedding_tokens=embed_limit,
                        )
                    )
                else:
                    spans.extend(
                        pack(
                            text,
                            blocks,
                            counter,
                            config.max_tokens,
                            config.overlap,
                            max_embedding_tokens=embed_limit,
                        )
                    )
        elif strategy == "sentence_window":
            units = sentences(text, region)
            for i, unit in enumerate(units):
                left, right = (
                    max(0, i - config.window_sentences),
                    min(len(units) - 1, i + config.window_sentences),
                )
                while left < i or right > i:
                    if counter.count(text[units[left][0] : units[right][1]]) <= config.parent_tokens:
                        break
                    if i - left >= right - i and left < i:
                        left += 1
                    elif right > i:
                        right -= 1
                for child in bounded(
                    text, unit, counter, config.max_tokens, max_embedding_tokens=embed_limit
                ):
                    window = (units[left][0], units[right][1])
                    if counter.count(text[window[0] : window[1]]) > config.parent_tokens:
                        window = child
                    entries.append((child, window, None, "sentence_window"))
            spans = []
        else:
            raise ValueError("Strategia non implementata")
        entries.extend((span, None, None, None) for span in spans)
    if strategy == "semantic":
        from raglab.semantic_chunking import cached_vectors, prepare_semantics

        if store is None or embedder is None:
            raise ValueError("Chunking semantico: servono Store ed embedding OpenRouter")
        prepare_semantics([document], config, counter, store, embedder, audit=audit, budget=budget)
        boundaries = []
        for units, buffered in semantic_units(
            document, config, counter, max_embedding_tokens=embed_limit
        ):
            if not units:
                continue
            vectors, hashes = cached_vectors(buffered, store, embedder.config)
            distances = np.clip(1 - np.sum(vectors[:-1] * vectors[1:], axis=1), 0, 2)
            current = units[0]
            for i, unit in enumerate(units[1:]):
                discontinuity = float(distances[i]) >= config.semantic_threshold
                full = not fits(
                    text,
                    (current[0], unit[1]),
                    counter,
                    config.max_tokens,
                    max_embedding_tokens=embed_limit,
                )
                split = full or (
                    discontinuity
                    and counter.count(text[current[0] : current[1]]) >= config.semantic_min_tokens
                )
                boundaries.append(
                    {
                        "offset": unit[0],
                        "distance": float(distances[i]),
                        "split": split,
                        "forced_by_budget": full,
                    }
                )
                if split:
                    entries.append((current, None, None, None))
                    current = unit
                else:
                    current = (current[0], unit[1])
            entries.append((current, None, None, None))
            if audit is not None:
                audit.setdefault("evidence", []).append(
                    {
                        "document_id": document.id,
                        "unit_spans": units,
                        "vector_artifacts": hashes,
                        "boundaries": boundaries.copy(),
                    }
                )
            boundaries = []
    chunks, seen = [], set()
    for span, context, parent, kind in entries:
        if span in seen:
            continue
        seen.add(span)
        source = SourceRange(document_id=document.id, start=span[0], end=span[1])
        section = next((u for u in document.units if u.start <= span[0] < u.end), None)
        value = text[span[0] : span[1]]
        chunks.append(
            Chunk(
                id=digest(
                    {
                        "source": source.model_dump(),
                        "config": config.effective_parameters(),
                        "tokenizer": counter.file_hash,
                        "version": VERSION,
                        "context": context,
                        "embedding": embedder.config.semantic_hash() if strategy == "semantic" else None,
                    }
                ),
                source=source,
                text=value,
                token_count=counter.count(value),
                embedding_input_tokens=counter.count("passage: " + value, special=True),
                page=section.page if section else None,
                section=section.section if section else None,
                metadata={
                    **document.metadata,
                    **(section.metadata if section else {}),
                    "name": document.name,
                    "format": document.format,
                    "chunking_strategy": strategy,
                },
                context_source=SourceRange(document_id=document.id, start=context[0], end=context[1])
                if context
                else None,
                parent_id=parent,
                context_kind=kind,
            )
        )
    return chunks
