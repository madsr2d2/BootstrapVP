"""docling raw output (a saved DoclingDocument) -> elements."""

# docling_core re-exports these names without declaring them public.
# pyright: reportPrivateImportUsage=false

from __future__ import annotations

from pathlib import Path

from canary.conversion.clauses import plain
from canary.conversion.grid import SPAN_LEFT, SPAN_UP, Grid, literal, pipe_table
from canary.conversion.records import Cell, Element, Span
from canary.conversion.specification_profile import SpecificationProfile

# File names of docling's raw output in a work directory.
DOCLING_JSON = "document.json"
DOCLING_MARKDOWN = "document.md"
# Where docling writes picture images when the document is saved.
PICTURES = "pictures"
# Where table images embedded in the JSON are written out as Figure crops.
TABLE_CROPS = "table-crops"


def _image_file(workdir: Path, uri: str) -> Path | None:
    """docling stores the image path as given at save time: absolute, or cwd-relative.

    A cache moved since then still holds the file in its own pictures folder. None for
    an image embedded in the JSON as a ``data:`` URI.
    """
    if uri.startswith("data:"):
        return None
    for candidate in (Path(uri), workdir / uri, workdir / PICTURES / Path(uri).name):
        if candidate.is_file():
            return candidate.resolve()
    return None


def _spans(document, prov) -> list[Span]:
    """Every provenance item as a (page, box) span, origin at the page's top-left."""
    spans = []
    for item in prov:
        box = item.bbox.to_top_left_origin(document.pages[item.page_no].size.height)
        spans.append(Span(page=item.page_no, bbox=(box.l, box.t, box.r, box.b)))
    return spans


def _caption_spans(document, item) -> list[Span]:
    return [span for ref in item.captions for span in _spans(document, ref.resolve(document).prov)]


def _cells(document, table) -> list[Cell]:
    """Each non-empty cell, with its box when docling gives one."""
    height = document.pages[table.prov[0].page_no].size.height
    cells = []
    for cell in table.data.table_cells:
        if not cell.text.strip():
            continue
        spans = []
        if cell.bbox is not None:
            box = cell.bbox.to_top_left_origin(height)
            spans = [Span(page=table.prov[0].page_no, bbox=(box.l, box.t, box.r, box.b))]
        cells.append(Cell(text=cell.text, provenance=spans))
    return cells


def _grid(table) -> Grid:
    """The rows docling recognised. Its Markdown export joins several header rows into one."""
    return [
        [
            SPAN_LEFT if col > cell.start_col_offset_idx
            else SPAN_UP if row > cell.start_row_offset_idx
            else literal(cell.text.strip())
            for col, cell in enumerate(cells)
        ]
        for row, cells in enumerate(table.data.grid)
    ]


def _table(document, item) -> Element:
    grid, caption = _grid(item), item.caption_text(document)
    return Element(
        kind="table",
        text="\n\n".join(part for part in (caption, pipe_table(grid)) if part),
        page=item.prov[0].page_no,
        provenance=_spans(document, item.prov),
        cells=_cells(document, item),
        grid=grid,
        caption=caption,
        caption_provenance=_caption_spans(document, item),
    )


def _picture(document, item, workdir: Path) -> Element:
    """A picture element: the item's caption, its saved image as crop, and its boxes."""
    prov = item.prov[0]
    uri = item.image.uri if item.image else None
    path = _image_file(workdir, str(uri)) if uri else None
    if path is None and item.image is not None and item.image.pil_image is not None:
        # docling saves picture images as files but embeds table images in the JSON.
        path = (workdir / TABLE_CROPS / f"{item.self_ref.rsplit('/', 1)[-1]}.png").resolve()
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            item.image.pil_image.save(path)
    return Element(
        kind="picture",
        text=item.caption_text(document),
        page=prov.page_no,
        crop_path=str(path) if path else None,
        provenance=_spans(document, item.prov),
        caption_provenance=_caption_spans(document, item),
    )


def load_elements(workdir: Path, profile: SpecificationProfile) -> list[Element]:
    from docling_core.types.doc import (
        DoclingDocument,
        FormulaItem,
        ListItem,
        PictureItem,
        SectionHeaderItem,
        TableItem,
        TextItem,
        TitleItem,
    )

    document = DoclingDocument.load_from_json(workdir / DOCLING_JSON)
    # Captions are emitted with the picture or table they belong to, not as loose text.
    attached_captions = {
        caption.cref
        for item, _ in document.iterate_items(traverse_pictures=True)
        if isinstance(item, (PictureItem, TableItem))
        for caption in item.captions
    }

    elements: list[Element] = []
    for item, _ in document.iterate_items():
        if not getattr(item, "prov", None) or getattr(item, "self_ref", None) in attached_captions:
            continue
        page = item.prov[0].page_no  # type: ignore[attr-defined]
        spans = _spans(document, item.prov)  # type: ignore[attr-defined]
        if isinstance(item, PictureItem) or (
            # A drawing docling read as a table, e.g. a frame layout: its caption decides
            # what it is (ADR 0008), and its table image is its crop.
            isinstance(item, TableItem)
            and profile.figure_number(plain(item.caption_text(document))) is not None
        ):
            elements.append(_picture(document, item, workdir))
        elif isinstance(item, TableItem):
            elements.append(_table(document, item))
        elif isinstance(item, (SectionHeaderItem, TitleItem)):
            elements.append(Element(kind="heading", text=item.text, page=page, provenance=spans))
        elif isinstance(item, FormulaItem):
            # Without formula enrichment docling detects formulas but keeps no text.
            if item.text.strip():
                elements.append(
                    Element(kind="formula", text=f"$${item.text}$$", page=page, provenance=spans)
                )
        elif isinstance(item, ListItem):
            # An enumerated item keeps the enumerator the PDF prints, e.g. "a)".
            if item.enumerated and item.marker:
                text = f"{item.marker} {item.text}"
            else:
                # docling leaves a glyph it does not know, e.g. of a symbol font, in the text.
                text = f"- {profile.list_marker.sub('', item.text)}"
            elements.append(Element(kind="text", text=text, page=page, provenance=spans))
        elif isinstance(item, TextItem) and item.self_ref not in attached_captions:
            elements.append(Element(kind="text", text=item.text, page=page, provenance=spans))
    return elements
