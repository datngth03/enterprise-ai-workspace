"""Cut a document into pieces small enough to search, without losing where each came from."""

import re
import textwrap
from bisect import bisect_right
from dataclasses import dataclass
from itertools import accumulate

from app.modules.documents.extraction import Line

# A starting point. EAW-111 measures Recall@5 and adjusts these numbers.
CHUNK_CHARACTERS = 1200
OVERLAP_CHARACTERS = 200
SHORT_SECTION_CHARACTERS = 200
MAX_HEADING_CHARACTERS = 150

# Where to cut, best first. A line break comes second: in a PDF it is only the end of a line.
_CUT_AFTER = [re.compile(r"[.!?;:]\s"), re.compile(r"\n"), re.compile(r"\s")]


@dataclass(frozen=True)
class Chunk:
    content: str
    heading: str | None
    page_from: int | None
    page_to: int | None


def split_into_chunks(lines: list[Line]) -> list[Chunk]:
    """A heading always starts a new chunk, so one chunk never mixes two articles."""
    chunks: list[Chunk] = []
    section: list[Line] = []
    path: list[Line] = []  # the headings above the current line, highest first
    for line in lines:
        if line.level is not None:
            # "Chương I. Quy định chung" says nothing alone. It joins the first article inside it.
            goes_deeper = not path or line.level > path[-1].level
            is_short = sum(len(item.text) for item in section) < SHORT_SECTION_CHARACTERS
            if section and not (goes_deeper and is_short):
                chunks += _split_section(section, path)
                section = []
            path = [heading for heading in path if heading.level < line.level] + [line]
        section.append(line)
    if section:
        chunks += _split_section(section, path)
    return chunks


def _split_section(lines: list[Line], path: list[Line]) -> list[Chunk]:
    text = "\n".join(line.text for line in lines)
    line_starts = [0, *accumulate(len(line.text) + 1 for line in lines)][:-1]
    heading = " > ".join(
        textwrap.shorten(item.text, MAX_HEADING_CHARACTERS, placeholder="…") for item in path
    )

    chunks = []
    start = 0
    while True:
        end = _find_end(text, start)
        chunks.append(
            Chunk(
                content=text[start:end].strip(),
                heading=heading or None,
                page_from=lines[bisect_right(line_starts, start) - 1].page,
                page_to=lines[bisect_right(line_starts, end - 1) - 1].page,
            )
        )
        if end == len(text):
            return chunks
        start = _find_next_start(text, end)


def _find_end(text: str, start: int) -> int:
    limit = start + CHUNK_CHARACTERS
    if limit >= len(text):
        return len(text)
    for pattern in _CUT_AFTER:
        ends = [
            match.end() for match in pattern.finditer(text, start + CHUNK_CHARACTERS // 2, limit)
        ]
        if ends:
            return ends[-1]
    return limit


def _find_next_start(text: str, end: int) -> int:
    """Step back a little: a sentence that is cut by one chunk is whole in the next one."""
    for pattern in _CUT_AFTER:
        match = pattern.search(text, end - OVERLAP_CHARACTERS, end)
        if match and match.end() < end:
            return match.end()
    return end
