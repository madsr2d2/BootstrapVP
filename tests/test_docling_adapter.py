"""docling adapter: a saved DoclingDocument -> parser-neutral elements."""

# docling_core re-exports these names without declaring them public.
# pyright: reportPrivateImportUsage=false

from pathlib import Path

from docling_core.types.doc import (
    BoundingBox,
    CoordOrigin,
    DocItemLabel,
    DoclingDocument,
    ImageRef,
    ProvenanceItem,
    Size,
    TableCell,
    TableData,
)
from docling_core.types.doc.base import ImageRefMode
from PIL import Image

from canary.conversion.adapters.docling import DOCLING_JSON, PICTURES, load_elements
from canary.conversion.clauses import build_clause_records
from specification_profiles import ISO, WISHBONE


def _prov(page: int) -> ProvenanceItem:
    return ProvenanceItem(
        page_no=page, bbox=BoundingBox(l=50, t=700, r=500, b=400), charspan=(0, 0)
    )


def _save(document: DoclingDocument, workdir: Path) -> None:
    document.save_as_json(
        workdir / DOCLING_JSON,
        artifacts_dir=(workdir / PICTURES).resolve(),
        image_mode=ImageRefMode.REFERENCED,
    )


def _document() -> DoclingDocument:
    document = DoclingDocument(name="spec")
    document.add_page(page_no=36, size=Size(width=600, height=800))
    document.add_heading("6.6 Frame layouts", prov=_prov(36))
    return document


def _captioned_table(document: DoclingDocument, caption: str, data: TableData, image: bool):
    label = document.add_text(label=DocItemLabel.CAPTION, text=caption, prov=_prov(36))
    table = document.add_table(data=data, caption=label, prov=_prov(36))
    if image:
        # Real crops are large: their embedded data URI is far longer than a file name.
        noise = Image.effect_noise((400, 200), 50).convert("RGB")
        table.image = ImageRef.from_pil(noise, dpi=144)
    return table


def test_a_captioned_table_with_no_cells_is_a_figure_cropped_from_its_table_image(tmp_path):
    document = _document()
    _captioned_table(document, "Figure 9 — A frame layout", TableData(), image=True)
    _save(document, tmp_path)

    records = build_clause_records(load_elements(tmp_path, ISO), ISO)

    [figure] = records[0].figures
    assert (figure.number, figure.page) == (9, 36)
    assert figure.crop_path is not None and Path(figure.crop_path).is_file()
    assert records[0].blocks == []


def test_a_captioned_table_with_no_cells_and_no_image_is_still_a_figure(tmp_path):
    document = _document()
    _captioned_table(document, "Figure 9 — A frame layout", TableData(), image=False)
    _save(document, tmp_path)

    records = build_clause_records(load_elements(tmp_path, ISO), ISO)

    assert [(f.number, f.crop_path) for f in records[0].figures] == [(9, None)]
    assert records[0].blocks == []


def test_a_captioned_table_with_cells_stays_a_table(tmp_path):
    document = _document()
    cell = TableCell(
        text="SOF", start_row_offset_idx=0, end_row_offset_idx=1,
        start_col_offset_idx=0, end_col_offset_idx=1,
    )
    data = TableData(num_rows=1, num_cols=1, table_cells=[cell])
    _captioned_table(document, "Table 4 — Bit fields", data, image=True)
    _save(document, tmp_path)

    records = build_clause_records(load_elements(tmp_path, ISO), ISO)

    assert records[0].figures == []
    assert [b.kind for b in records[0].blocks] == ["table"]
    assert "SOF" in records[0].blocks[0].markdown


def _cell(text: str, row: int, col: int, rows: int = 1, cols: int = 1, header: bool = False) -> TableCell:
    return TableCell(
        text=text, row_span=rows, col_span=cols, column_header=header,
        start_row_offset_idx=row, end_row_offset_idx=row + rows,
        start_col_offset_idx=col, end_col_offset_idx=col + cols,
    )


def test_a_table_captioned_as_a_figure_is_a_figure_even_with_cells(tmp_path):
    document = _document()
    data = TableData(num_rows=1, num_cols=1, table_cells=[_cell("SOF", 0, 0)])
    _captioned_table(document, "Figure 9 — A frame layout", data, image=True)
    _save(document, tmp_path)

    records = build_clause_records(load_elements(tmp_path, ISO), ISO)

    [figure] = records[0].figures
    assert figure.number == 9
    assert figure.crop_path is not None and Path(figure.crop_path).is_file()
    assert records[0].blocks == []


def test_a_captioned_table_with_no_cells_is_a_table_unless_its_caption_names_a_figure(tmp_path):
    document = _document()
    _captioned_table(document, "Table 4 — Bit fields", TableData(), image=True)
    _save(document, tmp_path)

    records = build_clause_records(load_elements(tmp_path, ISO), ISO)

    assert records[0].figures == []
    assert [(b.kind, b.caption, b.grid) for b in records[0].blocks] == [("table", "Table 4 — Bit fields", [])]


def test_a_table_keeps_its_rows_as_printed_with_merged_cells_marked(tmp_path):
    document = _document()
    cells = [
        _cell("Field", 0, 0, rows=2, header=True), _cell("Range", 0, 1, cols=2, header=True),
        _cell("min", 1, 1, header=True), _cell("max", 1, 2, header=True),
        _cell("a|b", 2, 0), _cell("<", 2, 1), _cell("4", 2, 2),
    ]
    document.add_table(data=TableData(num_rows=3, num_cols=3, table_cells=cells), prov=_prov(36))
    _save(document, tmp_path)

    [block] = build_clause_records(load_elements(tmp_path, ISO), ISO)[0].blocks

    assert block.grid == [["Field", "Range", "<"], ["^", "min", "max"], ["a|b", "\\<", "4"]]
    # What Mining reads: two header rows stay two rows, merged text repeated over its span.
    assert block.markdown.splitlines() == [
        "| Field | Range | Range |",
        "| --- | --- | --- |",
        "| Field | min | max |",
        "| a\\|b | < | 4 |",
    ]


def _span(page: int, top: float, bottom: float) -> ProvenanceItem:
    """A box from x 50 to 500, ``top`` and ``bottom`` measured from the page's top edge."""
    box = BoundingBox(
        l=50, t=800 - top, r=500, b=800 - bottom, coord_origin=CoordOrigin.BOTTOMLEFT
    )
    return ProvenanceItem(page_no=page, bbox=box, charspan=(0, 0))


def test_a_block_keeps_every_span_docling_gives_it_in_top_left_points(tmp_path):
    document = _document()
    document.add_page(page_no=37, size=Size(width=600, height=800))
    item = document.add_text(label=DocItemLabel.TEXT, text="split over a page", prov=_span(36, 700, 760))
    item.prov.append(_span(37, 60, 90))
    _save(document, tmp_path)

    [block] = build_clause_records(load_elements(tmp_path, ISO), ISO)[0].blocks

    assert [(s.page, s.bbox) for s in block.provenance] == [
        (36, (50, 700, 500, 760)), (37, (50, 60, 500, 90))
    ]


def test_a_clause_keeps_its_heading_box(tmp_path):
    document = DoclingDocument(name="spec")
    document.add_page(page_no=36, size=Size(width=600, height=800))
    document.add_heading("6.6 Frame layouts", prov=_span(36, 100, 112))

    [record] = build_clause_records(load_elements(_saved(document, tmp_path), ISO), ISO)

    assert [(s.page, s.bbox) for s in record.heading_provenance] == [(36, (50, 100, 500, 112))]


def _saved(document: DoclingDocument, workdir: Path) -> Path:
    _save(document, workdir)
    return workdir


def test_a_table_carries_its_cells_with_their_boxes_and_the_caption_printed_above_it(tmp_path):
    document = _document()
    cell = TableCell(
        text="SOF", bbox=BoundingBox(l=60, t=120, r=90, b=130, coord_origin=CoordOrigin.TOPLEFT),
        start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=1,
    )
    _captioned_table(
        document, "Table 4 — Bit fields", TableData(num_rows=1, num_cols=1, table_cells=[cell]),
        image=False,
    )

    [block] = build_clause_records(load_elements(_saved(document, tmp_path), ISO), ISO)[0].blocks

    assert [(c.text, [(s.page, s.bbox) for s in c.provenance]) for c in block.cells] == [
        ("SOF", [(36, (60, 120, 90, 130))])
    ]
    assert block.caption == "Table 4 — Bit fields"
    assert [s.page for s in block.caption_provenance] == [36]
    assert block.markdown.startswith("Table 4 — Bit fields\n\n|")


def test_a_list_item_keeps_the_enumerator_the_pdf_prints(tmp_path):
    document = _document()
    document.add_list_item("first", enumerated=True, marker="a)", prov=_prov(36))
    document.add_list_item("bullet", enumerated=False, marker="-", prov=_prov(36))

    blocks = build_clause_records(load_elements(_saved(document, tmp_path), ISO), ISO)[0].blocks

    assert [b.markdown for b in blocks] == ["a) first", "- bullet"]


def test_a_formula_is_a_formula_block_marked_machine_transcribed(tmp_path):
    document = _document()
    document.add_formula("x^2", prov=_prov(36))

    [block] = build_clause_records(load_elements(_saved(document, tmp_path), ISO), ISO)[0].blocks

    assert (block.kind, block.markdown, block.machine_transcribed) == ("formula", "$$x^2$$", True)
    assert [s.page for s in block.provenance] == [36]


def test_a_moved_conversion_cache_still_finds_its_picture_files(tmp_path):
    document = _document()
    label = document.add_text(label=DocItemLabel.CAPTION, text="Figure 9 — A frame layout", prov=_prov(36))
    picture = document.add_picture(caption=label, prov=_prov(36))
    picture.image = ImageRef.from_pil(Image.effect_noise((40, 20), 50).convert("RGB"), dpi=72)
    _save(document, tmp_path / "old")
    (tmp_path / "old").rename(tmp_path / "new")  # docling saved absolute picture paths

    [figure] = build_clause_records(load_elements(tmp_path / "new", ISO), ISO)[0].figures

    assert figure.crop_path is not None
    assert Path(figure.crop_path).is_file() and "new" in Path(figure.crop_path).parts


def test_a_list_glyph_the_parser_left_in_the_text_is_its_marker(tmp_path):
    document = _document()
    document.add_list_item("\ue00c CLOCK EDGE 0", prov=_prov(36))

    _, item = load_elements(_saved(document, tmp_path), WISHBONE)

    assert item.text == "- CLOCK EDGE 0"
