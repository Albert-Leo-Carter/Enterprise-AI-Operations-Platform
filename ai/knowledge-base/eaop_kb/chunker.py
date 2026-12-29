"""Heading-aware recursive character chunker (default chunk_size=600, overlap=80)."""

from __future__ import annotations

from dataclasses import dataclass

from eaop_kb.parser import ParsedSection


@dataclass(frozen=True)
class ChunkResult:
    chunk_index: int
    section_title: str
    page_anchor: str
    content: str
    token_count: int


def estimate_tokens(text: str) -> int:
    # Balanced token estimator for mixed CJK + Latin enterprise text
    if not text:
        return 0
    return max(1, (len(text) + 2) // 3)


def _split_recursive(text: str, chunk_size: int, overlap: int) -> list[str]:
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]

    separators = ("\n\n", "\n", "。", ". ", "；", "; ", " ")
    chunks: list[str] = []
    start = 0
    total = len(clean)
    step_floor = max(1, chunk_size - overlap)

    while start < total:
        end = min(total, start + chunk_size)
        if end < total:
            best_cut = -1
            window_start = start + max(1, chunk_size // 2)
            for sep in separators:
                pos = clean.rfind(sep, window_start, end)
                if pos != -1:
                    best_cut = pos + len(sep)
                    break
            if best_cut != -1:
                end = best_cut
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= total:
            break
        next_start = max(start + 1, end - overlap)
        if next_start <= start:
            next_start = start + step_floor
        start = next_start
    return chunks


def chunk_sections(
    sections: list[ParsedSection],
    *,
    chunk_size: int = 600,
    chunk_overlap: int = 80,
) -> list[ChunkResult]:
    """Split parsed document sections into overlapping chunks preserving section & anchor metadata."""
    safe_size = max(100, min(int(chunk_size), 4000))
    safe_overlap = max(0, min(int(chunk_overlap), safe_size // 2))

    results: list[ChunkResult] = []
    idx = 0
    for sec in sections:
        pieces = _split_recursive(sec.text, safe_size, safe_overlap)
        for piece in pieces:
            results.append(
                ChunkResult(
                    chunk_index=idx,
                    section_title=sec.section_title[:128],
                    page_anchor=sec.page_anchor[:64],
                    content=piece,
                    token_count=estimate_tokens(piece),
                )
            )
            idx += 1
    return results
