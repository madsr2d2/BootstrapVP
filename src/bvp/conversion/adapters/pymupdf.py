"""Pure-PyMuPDF PDF -> elements adapter (zero ML / Docling dependency).

Locates Figures (via ``figure_regions``), ruled/unruled Tables (via ``TextLayer.rules`` and
multi-column line geometry), display Formulas (via formula numbers and fraction bars), and
groups the remaining printed lines into headings and body paragraphs in reading order.
``rebuild.rebuilt_records`` then rebuilds Table grids, Formula LaTeX, scripts, and printed
headings deterministically from ``TextLayer``.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from bvp.conversion.clauses import clause_heading
from bvp.conversion.figure_regions import FigureRegion, load_figure_regions
from bvp.conversion.grid import Grid, literal, pipe_table
from bvp.conversion.rebuild_formulas import FORMULA_NUMBER, rebuilt_latex
from bvp.conversion.rebuild_tables import rebuilt_grid
from bvp.conversion.records import BBox, Cell, Element, Span, centre_in
from bvp.conversion.specification_profile import SpecificationProfile
from bvp.conversion.text_layer import Rule, TextLayer, TextLine

_RULE_TOUCH = 6.0
"""Points within which two Table rules belong to the same ruled Table."""
_SAME_ROW = 4.5
"""Max baseline difference (points) for two TextLines to share one visual row."""
_FORMULA_GAP = 25.0
"""Min horizontal gap (points) between a formula body and its right-aligned number."""
_FORMULA_REACH = 16.0
"""Max vertical gap (points) to absorb adjacent fraction bars / lines into a formula."""
_NUMBER_OPEN = re.compile(r"^(\d+)\.(?=\s|$)")
_ENUM_OPEN = re.compile(r"^(?:[a-z]\)|\(\d+\)|\d+\)|\d+\.(?=\s))")
_BIB_REF = re.compile(r"^\[\d+\]$")


def _visual_box(line: TextLine) -> BBox:
    """Tight visual bounding box of non-space characters in ``line`` using baselines & sizes."""
    xs0: list[float] = []
    xs1: list[float] = []
    ys0: list[float] = []
    ys1: list[float] = []
    for (ch, cb), (size, base) in zip(line.chars, line.prints, strict=True):
        if ch.isspace():
            continue
        xs0.append(cb[0])
        xs1.append(cb[2])
        ys0.append(base - size * 0.85)
        ys1.append(base + size * 0.25)
    if not xs0:
        return line.bbox
    return (min(xs0), min(ys0), max(xs1), max(ys1))


def _line_baseline(line: TextLine) -> float:
    """Dominant baseline of non-space characters in ``line``."""
    bases = [base for (ch, _), (_, base) in zip(line.chars, line.prints, strict=True) if not ch.isspace()]
    if not bases:
        return (line.bbox[1] + line.bbox[3]) / 2
    return Counter(round(b, 1) for b in bases).most_common(1)[0][0]


def _line_size(line: TextLine) -> float:
    """Dominant font size of non-space characters in ``line``."""
    sizes = [size for (ch, _), (size, _) in zip(line.chars, line.prints, strict=True) if not ch.isspace()]
    if not sizes:
        return 10.0
    return max(sizes)


def _line_bold(line: TextLine) -> bool:
    """Whether at least half of non-space characters in ``line`` are bold."""
    flags = [b for (ch, _), b in zip(line.chars, line.bolds, strict=True) if not ch.isspace()]
    return bool(flags) and sum(flags) >= len(flags) / 2


def _union(boxes: list[BBox]) -> BBox:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _overlaps(a: BBox, b: BBox, margin: float = 0.0) -> bool:
    return (
        a[0] - margin <= b[2]
        and b[0] - margin <= a[2]
        and a[1] - margin <= b[3]
        and b[1] - margin <= a[3]
    )


def _box_in_any(box: BBox, claimed: list[BBox], tolerance: float = 2.0) -> bool:
    return any(centre_in(box, c, tolerance) for c in claimed)


def _ruled_table_boxes(rules: list[Rule], claimed: list[BBox]) -> list[BBox]:
    """Connected components of horizontal+vertical rules that form ruled Tables."""
    usable = [
        r
        for r in rules
        if not _box_in_any((r.x0, r.y0, r.x1, r.y1), claimed, tolerance=2.0)
    ]
    if not usable:
        return []
    boxes = [(r.x0, r.y0, r.x1, r.y1) for r in usable]
    parent = list(range(len(usable)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(usable)):
        for j in range(i + 1, len(usable)):
            if _overlaps(boxes[i], boxes[j], _RULE_TOUCH):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj

    groups: dict[int, list[int]] = {}
    for i in range(len(usable)):
        groups.setdefault(find(i), []).append(i)

    found: list[BBox] = []
    for idxs in groups.values():
        h_rules = [usable[i] for i in idxs if usable[i].across]
        v_rules = [usable[i] for i in idxs if not usable[i].across]
        if len(h_rules) < 2 or len(v_rules) < 2:
            continue
        box = _union([boxes[i] for i in idxs])
        if (box[2] - box[0]) < 40.0 or (box[3] - box[1]) < 15.0:
            continue
        found.append(box)
    return sorted(found, key=lambda b: (b[1], b[0]))


def _horizontal_table_boxes(
    rules: list[Rule], claimed: list[BBox]
) -> list[BBox]:
    """Locate horizontal-only (booktabs-style) Tables framed by >=2 matching wide rules."""
    h_rules = sorted(
        (
            r
            for r in rules
            if r.across
            and (r.x1 - r.x0) >= 80.0
            and not _box_in_any((r.x0, r.y0, r.x1, r.y1), claimed, tolerance=3.0)
        ),
        key=lambda r: (r.y0, r.x0),
    )
    if len(h_rules) < 2:
        return []
    used = [False] * len(h_rules)
    boxes: list[BBox] = []
    for i, first in enumerate(h_rules):
        if used[i]:
            continue
        group = [first]
        used[i] = True
        for j in range(i + 1, len(h_rules)):
            if used[j]:
                continue
            cand = h_rules[j]
            if (
                abs(cand.x0 - first.x0) <= 15.0
                and abs(cand.x1 - first.x1) <= 15.0
                and 4.0 <= (cand.y0 - group[-1].y0) <= 160.0
            ):
                group.append(cand)
                used[j] = True
        if len(group) >= 2:
            box = (
                min(r.x0 for r in group),
                min(r.y0 for r in group),
                max(r.x1 for r in group),
                max(r.y1 for r in group),
            )
            if (box[3] - box[1]) >= 20.0:
                boxes.append(box)
    return boxes


def _pymupdf_table_grid(page, page_no: int, box: BBox) -> tuple[Grid, list[Cell]] | None:
    """Fallback table grid extraction via PyMuPDF's ``Page.find_tables`` for horizontal-only tables."""
    import pymupdf

    pad = (box[0] - 2.0, box[1] - 2.0, box[2] + 2.0, box[3] + 2.0)
    finder = page.find_tables(clip=pymupdf.Rect(pad))
    if not finder or not finder.tables:
        return None
    table = finder.tables[0]
    raw = table.extract()
    if not raw or len(raw) < 2 or max(len(row) for row in raw) < 2:
        return None
    grid: Grid = [[literal(" ".join((cell or "").split())) for cell in row] for row in raw]
    cells: list[Cell] = []
    for row_vals, row_boxes in zip(raw, table.rows, strict=False):
        for val, cbox in zip(row_vals, row_boxes.cells, strict=False):
            cleaned = " ".join((val or "").split())
            if cleaned and cbox is not None:
                cells.append(
                    Cell(
                        text=cleaned,
                        provenance=[Span(page=page_no, bbox=(cbox[0], cbox[1], cbox[2], cbox[3]))],
                    )
                )
    return grid, cells


def _group_visual_rows(lines: list[TextLine]) -> list[list[tuple[TextLine, BBox, float]]]:
    """Group TextLines sharing the same visual baseline (within ``_SAME_ROW``) into rows."""
    items = sorted(
        [(ln, _visual_box(ln), _line_baseline(ln)) for ln in lines if ln.text.strip()],
        key=lambda t: (t[2], t[1][0]),
    )
    rows: list[list[tuple[TextLine, BBox, float]]] = []
    for item in items:
        if rows and abs(item[2] - rows[-1][0][2]) <= _SAME_ROW:
            rows[-1].append(item)
        else:
            rows.append([item])
    for row in rows:
        row.sort(key=lambda t: t[1][0])
    return rows


def _is_clause_heading(text: str) -> bool:
    parsed = clause_heading(Element(kind="heading", text=text.strip(), page=1))
    if parsed is None:
        return False
    cid = parsed[0]
    # Real Clause IDs never start with 0 (avoids bold dates like "07 March" or bit "0 ...").
    return not cid.startswith("0")


def _unruled_table_boxes(
    layer: TextLayer,
    page: int,
    lines: list[TextLine],
    claimed: list[BBox],
    profile: SpecificationProfile,
) -> list[BBox]:
    """Locate unruled multi-column Tables (e.g. abbreviation lists, polynomial tables)."""
    if layer.is_contents_page(page):
        return []
    free = [
        ln
        for ln in lines
        if not layer.in_margin(ln)
        and not _box_in_any(_visual_box(ln), claimed)
        and not _is_clause_heading(ln.text)
    ]
    rows = _group_visual_rows(free)
    if len(rows) < 3:
        return []

    def is_multicolumn(row: list[tuple[TextLine, BBox, float]]) -> bool:
        if len(row) < 2:
            return False
        first_txt = row[0][0].text.strip()
        # Exclude right-aligned formula numbers, bibliography entries, and labelled NOTEs.
        if len(row) == 2 and FORMULA_NUMBER.match(row[1][0].text.strip()):
            return False
        if _BIB_REF.match(first_txt) or profile.opens_informative(first_txt):
            return False
        # Require a clear horizontal blank gap (>= 8pt) between adjacent columns.
        return any(row[i + 1][1][0] - row[i][1][2] >= 8.0 for i in range(len(row) - 1))

    tables: list[BBox] = []
    i = 0
    while i < len(rows):
        if not is_multicolumn(rows[i]):
            i += 1
            continue
        # Skip Figure Key legend blocks directly below a "Key" heading line.
        if i > 0 and len(rows[i - 1]) == 1 and rows[i - 1][0][0].text.strip() == "Key":
            i += 1
            while i < len(rows) and is_multicolumn(rows[i]):
                i += 1
            continue
        start = i
        last_y = rows[i][0][2]
        i += 1
        while i < len(rows):
            gap = rows[i][0][2] - last_y
            if gap > 28.0:
                break
            if is_multicolumn(rows[i]):
                last_y = rows[i][0][2]
                i += 1
            elif (
                len(rows[i]) == 1
                and rows[i][0][1][0] > rows[start][0][1][0] + 20.0
                and i + 1 < len(rows)
                and is_multicolumn(rows[i + 1])
                and (rows[i + 1][0][2] - rows[i][0][2]) <= 22.0
            ):
                # Wrapped continuation line in a right-hand column.
                last_y = rows[i][0][2]
                i += 1
            else:
                break
        run = rows[start:i]
        multi_count = sum(is_multicolumn(r) for r in run)
        if multi_count >= 3:
            # Reject margin line-numbered prose (e.g. OASIS specs: col 0 is sequential integers).
            col0 = [r[0][0].text.strip() for r in run if is_multicolumn(r)]
            if all(s.isdigit() for s in col0):
                nums = [int(s) for s in col0]
                if all(b > a for a, b in zip(nums, nums[1:], strict=False)):
                    continue
            cand = _union([vb for row in run for _, vb, _ in row])
            # Pad slightly vertically so rebuilt_grid captures full glyph boxes.
            padded = (cand[0] - 2.0, cand[1] - 2.0, cand[2] + 2.0, cand[3] + 2.0)
            if rebuilt_grid(layer, page, padded) is not None:
                tables.append(padded)
    return tables


def _formula_boxes(
    layer: TextLayer,
    page: int,
    lines: list[TextLine],
    claimed: list[BBox],
) -> list[tuple[BBox, str]]:
    """Locate display Formulas by right-aligned formula numbers and horizontal fraction bars."""
    page_w = layer.sizes[page][0]
    free_lines = [
        (ln, _visual_box(ln), _line_baseline(ln))
        for ln in lines
        if ln.text.strip()
        and not layer.in_margin(ln)
        and not _box_in_any(_visual_box(ln), claimed)
    ]
    if not free_lines:
        return []

    # Candidate horizontal fraction bars not inside any claimed Table/Figure.
    bars = [
        r
        for r in layer.rules.get(page, [])
        if r.across
        and 8.0 <= (r.x1 - r.x0) <= page_w * 0.65
        and not _box_in_any((r.x0, r.y0, r.x1, r.y1), claimed, tolerance=3.0)
    ]

    # Identify right-aligned formula number tokens: either a standalone TextLine "(1)" or
    # trailing token on a line separated by >= _FORMULA_GAP.
    num_anchors: list[tuple[BBox, float]] = []
    for ln, vb, base in free_lines:
        txt = ln.text.strip()
        if FORMULA_NUMBER.match(txt) and vb[2] >= page_w * 0.72:
            num_anchors.append((vb, base))
            continue
        # Check trailing "(N)" on the same TextLine with a wide gap before it.
        tokens = txt.split()
        if len(tokens) >= 2 and FORMULA_NUMBER.match(tokens[-1]) and vb[2] >= page_w * 0.72:
            tail = tokens[-1]
            # Find x0 of the trailing token and x1 of the preceding non-space char.
            non_ws = [(ch, cb) for ch, cb in ln.chars if not ch.isspace()]
            if len(non_ws) > len(tail):
                tail_x0 = non_ws[-len(tail)][1][0]
                prev_x1 = non_ws[-len(tail) - 1][1][2]
                if tail_x0 - prev_x1 >= _FORMULA_GAP:
                    num_anchors.append((vb, base))

    found: list[tuple[BBox, str]] = []
    used_boxes: list[BBox] = list(claimed)

    def _is_prose_line(ln: TextLine, vb: BBox) -> bool:
        txt = ln.text.strip()
        words = re.findall(r"[A-Za-z]{2,}", txt)
        if len(words) >= 5:
            return True
        if len(words) >= 3 and txt.endswith("."):
            return True
        return False

    def _bar_has_fraction_glyphs(r: Rule) -> bool:
        above = below = False
        for ln, vb, _ in free_lines:
            if _is_prose_line(ln, vb) or _box_in_any(vb, used_boxes):
                continue
            if vb[2] < r.x0 - 2.0 or vb[0] > r.x1 + 2.0:
                continue
            if r.y0 - 16.0 <= vb[3] <= r.y0 + 3.0 and vb[1] < r.y0:
                above = True
            if r.y0 - 3.0 <= vb[1] <= r.y0 + 16.0 and vb[3] > r.y0:
                below = True
            if above and below:
                return True
        return False

    for idx, (anchor_box, anchor_base) in enumerate(num_anchors):
        # Bound vertical expansion by neighboring formula numbers so stacked formulas don't merge.
        prev_base = num_anchors[idx - 1][1] if idx > 0 else 0.0
        next_base = num_anchors[idx + 1][1] if idx + 1 < len(num_anchors) else layer.sizes[page][1]
        y_min = (prev_base + anchor_base) / 2 if idx > 0 and (anchor_base - prev_base) < 90 else anchor_base - 45.0
        y_max = (anchor_base + next_base) / 2 if idx + 1 < len(num_anchors) and (next_base - anchor_base) < 90 else anchor_base + 45.0

        # Seed band with lines sharing the anchor's vertical neighborhood (non-prose).
        band_y0, band_y1 = anchor_box[1], anchor_box[3]
        selected: list[BBox] = [anchor_box]

        changed = True
        while changed:
            changed = False
            for r in bars:
                if (
                    y_min <= r.y0 <= y_max
                    and band_y0 - 8.0 <= r.y0 <= band_y1 + 8.0
                    and _bar_has_fraction_glyphs(r)
                ):
                    rb = (r.x0, r.y0, r.x1, r.y1)
                    if rb not in selected:
                        selected.append(rb)
                        band_y0 = min(band_y0, r.y0 - 2.0)
                        band_y1 = max(band_y1, r.y1 + 2.0)
                        changed = True
            for ln, vb, base in free_lines:
                if vb in selected or _box_in_any(vb, used_boxes):
                    continue
                if not (y_min <= base <= y_max):
                    continue
                if FORMULA_NUMBER.match(ln.text.strip()) and abs(base - anchor_base) > _SAME_ROW:
                    continue
                if _is_prose_line(ln, vb):
                    continue
                # Absorb lines vertically overlapping or tightly adjacent to the current band.
                if band_y0 - _FORMULA_REACH <= vb[3] and vb[1] <= band_y1 + _FORMULA_REACH:
                    if abs(base - anchor_base) <= 10.0 or any(
                        band_y0 - 14.0 <= r.y0 <= band_y1 + 14.0
                        for r in bars
                        if (r.x0, r.y0, r.x1, r.y1) in selected
                    ):
                        selected.append(vb)
                        band_y0 = min(band_y0, vb[1])
                        band_y1 = max(band_y1, vb[3])
                        changed = True

        box = _union(selected)
        padded = (box[0] - 2.0, box[1] - 2.0, box[2] + 2.0, box[3] + 2.0)
        latex = rebuilt_latex(layer, page, padded)
        if latex is not None:
            found.append((padded, f"$${latex}$$"))
            used_boxes.append(padded)

    return found


def _text_elements(
    layer: TextLayer,
    page: int,
    lines: list[TextLine],
    claimed: list[BBox],
    profile: SpecificationProfile,
    *,
    body_size: float,
    has_bold_headings: bool,
) -> list[Element]:
    """Group remaining non-claimed TextLines into heading and paragraph Elements."""
    free = [
        (ln, _visual_box(ln), _line_baseline(ln), _line_size(ln), _line_bold(ln))
        for ln in lines
        if ln.text.strip() and not _box_in_any(_visual_box(ln), claimed)
    ]
    if not free:
        return []
    # Keep reading order: top-to-bottom by visual baseline, left-to-right within same row.
    free.sort(key=lambda t: (round(t[2] / _SAME_ROW), t[1][0]))

    list_chars = set(profile.list_glyphs)

    def _is_list_open(text: str) -> bool:
        s = text.lstrip()
        return bool(s) and (s[0] in list_chars or bool(_ENUM_OPEN.match(s)))

    def _is_wrapped_number(text: str, box: BBox) -> bool:
        """Whether a line opens with a number that ends the sentence of the line above, as in
        "reaches the value / 11. Then": no list is open, none starts at 1, and it is not indented."""
        number = _NUMBER_OPEN.match(text)
        above = buf[-1][0].text.strip()
        return (
            number is not None
            and int(number[1]) != 1
            and buf_kind == "text"
            and above[-1] not in ".:;,!?"
            and not _is_list_open(buf[0][0].text)
            and abs(box[0] - buf[-1][1][0]) <= 2.0
        )

    is_toc = layer.is_contents_page(page)

    def _is_heading(ln: TextLine, bold: bool, size: float) -> bool:
        if is_toc:
            return False
        txt = ln.text.strip()
        if _is_clause_heading(txt):
            if bold or size >= body_size + 0.5:
                return True
            if not has_bold_headings and len(txt) <= 90 and not txt.endswith("."):
                return True
        if bold and len(txt) <= 100 and not txt.endswith(".") and not _is_list_open(txt) and size >= 10.5:
            return True
        return False

    elements: list[Element] = []
    buf: list[tuple[TextLine, BBox, float, float, bool]] = []
    buf_kind: str = "text"

    def flush() -> None:
        if not buf:
            return
        text_parts: list[str] = []
        for idx, (ln, vb, base, _, _) in enumerate(buf):
            part = ln.text.strip()
            if idx == 0:
                text_parts.append(part)
            elif abs(base - buf[idx - 1][2]) <= _SAME_ROW:
                text_parts[-1] = f"{text_parts[-1]} {part}"
            elif text_parts[-1].endswith("-") and part and part[0].islower():
                text_parts[-1] = text_parts[-1][:-1] + part
            else:
                text_parts.append(part)
        joined = " ".join(text_parts)
        box = _union([b for _, b, _, _, _ in buf])
        kind = "heading" if buf_kind == "heading" else "text"
        elements.append(
            Element(
                kind=kind,
                text=joined,
                page=page,
                provenance=[Span(page=page, bbox=box)],
            )
        )
        buf.clear()

    for item in free:
        ln, vb, base, size, bold = item
        txt = ln.text.strip()
        heading = _is_heading(ln, bold, size)
        if not buf:
            buf.append(item)
            buf_kind = "heading" if heading else "text"
            continue

        prev_ln, prev_vb, prev_base, prev_size, _ = buf[-1]
        prev_txt = prev_ln.text.strip()
        vgap = base - prev_base
        same_row = abs(vgap) <= _SAME_ROW
        prev_is_bullet = len(prev_txt) == 1 and prev_txt in list_chars
        # "NOTE", a wide gap, then the note: one block, or the note is read as binding.
        prev_is_label = len(buf) == 1 and profile.is_informative_label(prev_txt)
        wide_hgap = same_row and not (prev_is_bullet or prev_is_label) and (vb[0] - prev_vb[2]) > 12.0
        new_block = (
            heading
            or buf_kind == "heading"
            or wide_hgap
            or (_is_list_open(txt) and not _is_wrapped_number(txt, vb))
            or (not same_row and vgap > max(prev_size, size) * 1.55)
            or (not same_row and profile.table_part(txt) is not None)
            or (not same_row and profile.table_part(prev_txt) is not None)
            or (not same_row and layer.in_margin(ln) != layer.in_margin(prev_ln))
        )
        if new_block:
            flush()
            buf.append(item)
            buf_kind = "heading" if heading else "text"
        else:
            buf.append(item)
    flush()
    return elements


def _document_typography(layer: TextLayer) -> tuple[float, bool]:
    """Modal body font size and whether the PDF prints numbered Clause headings in bold."""
    sizes: Counter[float] = Counter()
    bold_headings = 0
    for page, page_lines in layer.pages.items():
        if layer.is_contents_page(page):
            continue
        for ln in page_lines:
            if not ln.text.strip() or layer.in_margin(ln):
                continue
            sizes[round(_line_size(ln), 1)] += 1
            if _line_bold(ln) and _is_clause_heading(ln.text):
                bold_headings += 1
    body_size = sizes.most_common(1)[0][0] if sizes else 10.0
    return body_size, bold_headings > 0


def load_elements(
    pdf: Path, layer: TextLayer, profile: SpecificationProfile
) -> list[Element]:
    """Extract ordered Elements from ``pdf`` using only PyMuPDF and ``TextLayer``."""
    import pymupdf

    regions_by_page: dict[int, list[FigureRegion]] = {}
    for region in load_figure_regions(pdf, profile).values():
        regions_by_page.setdefault(region.page, []).append(region)

    body_size, has_bold_headings = _document_typography(layer)
    all_elements: list[Element] = []
    with pymupdf.open(pdf) as doc:
        for page in sorted(layer.pages):
            page_lines = layer.lines(page)
            page_elements: list[Element] = []
            claimed: list[BBox] = []

            # 1. Figures (from caption + vector cluster analysis).
            # Keep any "Key" legend block above the caption as readable text (only claim the drawing above Key).
            for region in regions_by_page.get(page, []):
                box = region.bbox or region.caption_bbox
                page_elements.append(
                    Element(
                        kind="picture",
                        text=region.caption,
                        page=page,
                        provenance=[Span(page=page, bbox=box)],
                        caption_provenance=[Span(page=page, bbox=region.caption_bbox)],
                    )
                )
                claim_box = box
                if region.bbox is not None:
                    key_heads = [
                        _visual_box(ln)[1]
                        for ln in page_lines
                        if ln.text.strip() == "Key"
                        and region.bbox[1] <= _visual_box(ln)[1] < region.caption_bbox[1]
                    ]
                    if key_heads:
                        key_y = max(key_heads)
                        if key_y > region.bbox[1] + 5.0:
                            claim_box = (region.bbox[0], region.bbox[1], region.bbox[2], key_y - 2.0)
                claimed.append(claim_box)
                claimed.append(region.caption_bbox)

            # 2. Ruled Tables (from horizontal+vertical PDF rules).
            # Leave text/grid empty so rebuild.rebuilt_records fills them with source="pdf", agreed=False (ADR 0017).
            for tbox in _ruled_table_boxes(layer.rules.get(page, []), claimed):
                found = rebuilt_grid(layer, page, tbox)
                if found is not None:
                    grid, _ = found
                    if len(grid) < 2 and (not grid or len(grid[0]) < 2):
                        continue
                    if all(len(row) < 2 for row in grid):
                        continue
                    page_elements.append(
                        Element(
                            kind="table",
                            text="",
                            page=page,
                            provenance=[Span(page=page, bbox=tbox)],
                        )
                    )
                    claimed.append(tbox)

            # 2b. Horizontal-only (booktabs) Tables via PyMuPDF's Page.find_tables.
            for tbox in _horizontal_table_boxes(layer.rules.get(page, []), claimed):
                if any(  # a rule under a heading and one of a Table below frame no Table
                    _line_size(ln) > body_size and _is_clause_heading(ln.text) and centre_in(ln.bbox, tbox, 0)
                    for ln in page_lines
                ):
                    continue
                found = _pymupdf_table_grid(doc[page - 1], page, tbox)
                if found is not None:
                    grid, cells = found
                    page_elements.append(
                        Element(
                            kind="table",
                            text=pipe_table(grid),
                            page=page,
                            provenance=[Span(page=page, bbox=tbox)],
                            cells=cells,
                            grid=grid,
                        )
                    )
                    claimed.append(tbox)

            # 3. Unruled Tables (multi-column text runs that pass rebuilt_grid).
            for tbox in _unruled_table_boxes(layer, page, page_lines, claimed, profile):
                page_elements.append(
                    Element(
                        kind="table",
                        text="",
                        page=page,
                        provenance=[Span(page=page, bbox=tbox)],
                    )
                )
                claimed.append(tbox)

            # 4. Display Formulas (numbered formulas + fraction bars).
            for fbox, _ in _formula_boxes(layer, page, page_lines, claimed):
                page_elements.append(
                    Element(
                        kind="formula",
                        text="",
                        page=page,
                        provenance=[Span(page=page, bbox=fbox)],
                    )
                )
                claimed.append(fbox)

            # 5. Headings and body paragraphs from all remaining lines.
            page_elements.extend(
                _text_elements(
                    layer,
                    page,
                    page_lines,
                    claimed,
                    profile,
                    body_size=body_size,
                    has_bold_headings=has_bold_headings,
                )
            )

            # Order all elements on this page top-to-bottom.
            page_elements.sort(key=lambda e: (e.provenance[0].bbox[1], e.provenance[0].bbox[0]))
            all_elements.extend(page_elements)

    return all_elements
