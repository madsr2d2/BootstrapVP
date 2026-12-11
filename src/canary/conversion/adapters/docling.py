"""docling raw output (a saved DoclingDocument) -> elements."""

# docling_core re-exports these names without declaring them public.
# pyright: reportPrivateImportUsage=false

from __future__ import annotations

from pathlib import Path

from canary.conversion.records import Element

# File names of docling's raw output in a work directory.
DOCLING_JSON = "document.json"
DOCLING_MARKDOWN = "document.md"
# Where table images embedded in the JSON are written out as Figure crops.
TABLE_CROPS = "table-crops"


def _image_file(workdir: Path, uri: str) -> Path | None:
    """docling stores the image path as given at save time: absolute, or cwd-relative.

    None for an image embedded in the JSON as a ``data:`` URI.
    """
    if uri.startswith("data:"):
        return None
    for candidate in (Path(uri), workdir / uri):
        if candidate.is_file():
            return candidate.resolve()
    return None


def _picture(document, item, workdir: Path) -> Element:
    """A picture element: the item's caption, its saved image as crop, and its box."""
    prov = item.prov[0]
    uri = item.image.uri if item.image else None
    path = _image_file(workdir, str(uri)) if uri else None
    if path is None and item.image is not None and item.image.pil_image is not None:
        # docling saves picture images as files but embeds table images in the JSON.
        path = (workdir / TABLE_CROPS / f"{item.self_ref.rsplit('/', 1)[-1]}.png").resolve()
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            item.image.pil_image.save(path)
    box = prov.bbox.to_top_left_origin(document.pages[prov.page_no].size.height)
    return Element(
        kind="picture",
        text=item.caption_text(document),
        page=prov.page_no,
        crop_path=str(path) if path else None,
        bbox=(box.l, box.t, box.r, box.b),
    )


def load_elements(workdir: Path) -> list[Element]:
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
        if isinstance(item, PictureItem) or (
            # A captioned table with no cells is a drawing docling read as a table, e.g. a
            # frame layout: its caption decides what it is, and its table image is its crop.
            isinstance(item, TableItem) and not item.data.table_cells and item.captions
        ):
            elements.append(_picture(document, item, workdir))
        elif isinstance(item, TableItem):
            elements.append(
                Element(kind="table", text=item.export_to_markdown(document), page=page)
            )
            caption = item.caption_text(document)
            if caption:
                elements.append(Element(kind="text", text=caption, page=page))
        elif isinstance(item, (SectionHeaderItem, TitleItem)):
            elements.append(Element(kind="heading", text=item.text, page=page))
        elif isinstance(item, FormulaItem):
            # Without formula enrichment docling detects formulas but keeps no text.
            if item.text.strip():
                elements.append(Element(kind="text", text=f"$${item.text}$$", page=page))
        elif isinstance(item, ListItem):
            elements.append(Element(kind="text", text=f"- {item.text}", page=page))
        elif isinstance(item, TextItem) and item.self_ref not in attached_captions:
            elements.append(Element(kind="text", text=item.text, page=page))
    return elements
