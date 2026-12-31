import re

from app.modules.documents.chunking import CHUNK_CHARACTERS, OVERLAP_CHARACTERS, split_into_chunks
from app.modules.documents.extraction import Line, heading_level


def lines_of(text: str) -> list[Line]:
    return [Line(line, level=heading_level(line)) for line in text.strip().splitlines()]


def test_every_chunk_knows_its_pages() -> None:
    # Every sentence carries its own page and number, so the result can be checked by reading it.
    lines = [
        Line(f"[{page}:{row}] người lao động được nghỉ mười hai ngày phép mỗi năm.", page=page)
        for page in range(1, 8)
        for row in range(23)
    ]

    chunks = split_into_chunks(lines)

    seen = set()
    for chunk in chunks:
        pages = [int(page) for page in re.findall(r"\[(\d+):", chunk.content)]
        assert (chunk.page_from, chunk.page_to) == (min(pages), max(pages))
        assert len(chunk.content) <= CHUNK_CHARACTERS
        seen |= {line.text for line in lines if line.text in chunk.content}
    assert seen == {line.text for line in lines}  # every sentence is whole somewhere
    assert any(chunk.page_from != chunk.page_to for chunk in chunks)


def test_neighbours_overlap_and_start_at_a_sentence() -> None:
    text = " ".join(f"Câu số {i} nói về nghỉ phép." for i in range(200))

    chunks = split_into_chunks([Line(text)])

    assert len(chunks) > 3
    for left, right in zip(chunks, chunks[1:], strict=False):
        assert left.content.endswith(".")
        assert right.content.startswith("Câu số")
        overlap = next(
            size
            for size in range(OVERLAP_CHARACTERS, 0, -1)
            if right.content[:size] in left.content
        )
        assert overlap > OVERLAP_CHARACTERS / 2


def test_one_chunk_never_mixes_two_articles() -> None:
    chunks = split_into_chunks(
        lines_of(
            """
CÔNG TY MINH AN
CHƯƠNG I
QUY ĐỊNH CHUNG
Điều 1. Giờ làm
Từ 8 giờ.
Điều 2. Nghỉ phép
12 ngày.
CHƯƠNG II
LƯƠNG
Điều 3. Kỳ lương
Ngày 5.
"""
        )
    )

    assert [(chunk.heading, chunk.content) for chunk in chunks] == [
        (
            "CHƯƠNG I > Điều 1. Giờ làm",
            "CÔNG TY MINH AN\nCHƯƠNG I\nQUY ĐỊNH CHUNG\nĐiều 1. Giờ làm\nTừ 8 giờ.",
        ),
        ("CHƯƠNG I > Điều 2. Nghỉ phép", "Điều 2. Nghỉ phép\n12 ngày."),
        ("CHƯƠNG II > Điều 3. Kỳ lương", "CHƯƠNG II\nLƯƠNG\nĐiều 3. Kỳ lương\nNgày 5."),
    ]


def test_every_part_of_a_long_article_keeps_the_heading() -> None:
    lines = [Line("Điều 7. Kỷ luật", page=3, level=4), Line("Không được đi muộn. " * 200, page=3)]

    chunks = split_into_chunks(lines)

    assert len(chunks) > 2
    assert {chunk.heading for chunk in chunks} == {"Điều 7. Kỷ luật"}


def test_text_without_any_space_still_ends() -> None:
    chunks = split_into_chunks([Line("x" * 5000)])

    assert "".join(chunk.content for chunk in chunks) == "x" * 5000


def test_no_lines_no_chunks() -> None:
    assert split_into_chunks([]) == []
