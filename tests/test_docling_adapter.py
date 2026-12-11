"""docling adapter: a saved DoclingDocument -> parser-neutral elements."""

# docling_core re-exports these names without declaring them public.
# pyright: reportPrivateImportUsage=false

from pathlib import Path

from docling_core.types.doc import (
    BoundingBox,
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

from canary.conversion.adapters.docling import DOCLING_JSON, load_elements
from canary.conversion.clauses import build_clause_records


def _prov(page: int) -> ProvenanceItem:
    return ProvenanceItem(
        page_no=page, bbox=BoundingBox(l=50, t=700, r=500, b=400), charspan=(0, 0)
    )


def _save(document: DoclingDocument, workdir: Path) -> None:
    document.save_as_json(
        workdir / DOCLING_JSON,
        artifacts_dir=(workdir / "pictures").resolve(),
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

    records = build_clause_records(load_elements(tmp_path))

    [figure] = records[0].figures
    assert (figure.number, figure.page) == (9, 36)
    assert figure.crop_path is not None and Path(figure.crop_path).is_file()
    assert records[0].blocks == []


def test_a_captioned_table_with_no_cells_and_no_image_is_still_a_figure(tmp_path):
    document = _document()
    _captioned_table(document, "Figure 9 — A frame layout", TableData(), image=False)
    _save(document, tmp_path)

    records = build_clause_records(load_elements(tmp_path))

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

    records = build_clause_records(load_elements(tmp_path))

    assert records[0].figures == []
    assert [b.kind for b in records[0].blocks] == ["table", "text"]
    assert "SOF" in records[0].blocks[0].markdown
