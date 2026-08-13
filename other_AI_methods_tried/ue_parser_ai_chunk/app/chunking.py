from __future__ import annotations
from dataclasses import dataclass

DEFAULT_ANCHORS = [
    "supportedBandListNR",
    "supportedBandListEUTRA",
    "featureSetCombination",
    "ca-ParametersNR",
]

@dataclass
class Chunk:
    chunk_id: int
    start_line: int
    end_line: int
    text: str
    anchor: str | None = None

def _brace_delta(line: str) -> int:
    return line.count("{") - line.count("}")

def chunk_by_structure(
    lines: list[str],
    anchors: list[str] | None = None,
    max_lines_per_chunk: int = 900,
    min_lines_per_chunk: int = 60,
) -> list[Chunk]:
    """
    Chunking strategy:
    - Start a chunk when an anchor keyword appears (only when not already in a chunk).
    - Track brace depth to try to close chunks at structural boundaries.
    - Avoid micro-chunks: only close on depth return if the chunk has at least min_lines_per_chunk lines.
    - Always force-close if chunk exceeds max_lines_per_chunk.
    """
    anchors = anchors or DEFAULT_ANCHORS

    chunks: list[Chunk] = []
    depth = 0

    cur_start: int | None = None
    cur_depth0: int | None = None
    cur_anchor: str | None = None
    cur_buf: list[str] = []

    def flush(end_line: int):
        nonlocal cur_start, cur_depth0, cur_anchor, cur_buf
        if cur_start is None:
            return

        text = "".join(cur_buf).strip("\n")
        if text.strip():
            chunks.append(
                Chunk(
                    chunk_id=len(chunks) + 1,
                    start_line=cur_start,
                    end_line=end_line,
                    text=text,
                    anchor=cur_anchor,
                )
            )

        cur_start = None
        cur_depth0 = None
        cur_anchor = None
        cur_buf = []

    for idx, line in enumerate(lines, start=1):
        # detect anchor hit
        hit_anchor = None
        for a in anchors:
            if a in line:
                hit_anchor = a
                break

        # start a chunk only if we are not already in one
        if hit_anchor and cur_start is None:
            cur_start = idx
            cur_depth0 = depth
            cur_anchor = hit_anchor
            cur_buf = []

        # collect lines if inside chunk
        if cur_start is not None:
            cur_buf.append(line)

            # force close if too large
            if (idx - cur_start + 1) >= max_lines_per_chunk:
                flush(idx)

        # update depth
        depth += _brace_delta(line)

        # close at structural boundary if large enough
        if cur_start is not None and cur_depth0 is not None:
            if depth <= cur_depth0 and (idx - cur_start + 1) >= min_lines_per_chunk:
                flush(idx)

    if cur_start is not None:
        flush(len(lines))

    # fallback: if anchors produced nothing, chunk by fixed size
    if not chunks:
        step = max_lines_per_chunk
        for i in range(0, len(lines), step):
            part = "".join(lines[i : i + step]).strip("\n")
            if part.strip():
                chunks.append(
                    Chunk(
                        chunk_id=len(chunks) + 1,
                        start_line=i + 1,
                        end_line=min(i + step, len(lines)),
                        text=part,
                        anchor=None,
                    )
                )

    return chunks