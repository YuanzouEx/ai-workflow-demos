"""Deterministic, overlap-aware transcript chunking for >threshold inputs."""

from __future__ import annotations

from dataclasses import dataclass

from .text_utils import is_probable_speaker_line


@dataclass(frozen=True)
class Segment:
    line: int  # 1-based original line number
    text: str
    is_boundary: bool = False


@dataclass(frozen=True)
class Chunk:
    index: int
    segments: tuple[Segment, ...]

    def render(self) -> str:
        return "\n".join(f"[L{s.line:04d}] {s.text}" for s in self.segments)

    @property
    def char_count(self) -> int:
        return sum(len(s.text) + 1 for s in self.segments)


def _small_segments(lines: list[str], limit: int) -> list[Segment]:
    segments: list[Segment] = []
    for number, raw in enumerate(lines, start=1):
        line = raw.rstrip()
        if not line.strip():
            continue
        boundary = is_probable_speaker_line(line)
        if len(line) <= limit:
            segments.append(Segment(number, line, boundary))
            continue
        # A single huge line (e.g. a pasted wall of text): split with a small overlap.
        overlap = min(200, max(0, limit // 8))
        step = max(1, limit - overlap)
        start = 0
        while start < len(line):
            piece = line[start : start + limit]
            segments.append(Segment(number, piece, boundary and start == 0))
            if start + limit >= len(line):
                break
            start += step
    return segments


def plan_chunks(text: str, threshold: int = 4000, max_overlap_segments: int = 2,
                max_overlap_chars: int = 300) -> list[Chunk]:
    """Split a transcript into line-numbered chunks.

    - Every non-empty part of every line is covered.
    - Consecutive chunks repeat up to two tail segments (<=300 chars) from
      the previous chunk so cross-boundary references remain visible.
    - A small speaker-turn boundary backtrack avoids splitting a long turn
      in the middle when possible.
    - A single very long line is windowed with a small character overlap.
    """

    if threshold <= 0:
        raise ValueError("chunk threshold must be positive")
    lines = text.split("\n")
    segments = _small_segments(lines, threshold)
    if not segments:
        return []

    chunks: list[Chunk] = []
    n = len(segments)
    start = 0
    while start < n:
        end = start
        size = 0
        while end < n:
            add = len(segments[end].text) + 1
            if end > start and size + add > threshold:
                break
            size += add
            end += 1
            if size >= threshold:
                break
        # Prefer not to stop in the middle of a speaker turn.
        if end < n and end > start + 1:
            for k in range(end - 1, start, -1):
                if segments[k].is_boundary:
                    end = k
                    break
        if end <= start:  # defensive: always make progress
            end = min(n, start + 1)
        chunk_segments = tuple(segments[start:end])
        chunks.append(Chunk(index=len(chunks), segments=chunk_segments))
        if end >= n:
            break
        # Tail overlap for continuity into the next chunk.
        overlap: list[Segment] = []
        budget = max_overlap_chars
        for seg in reversed(chunk_segments):
            if len(overlap) >= max_overlap_segments:
                break
            cost = len(seg.text) + 1
            if cost > budget:
                break
            overlap.insert(0, seg)
            budget -= cost
        next_start = end - len(overlap)
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks
