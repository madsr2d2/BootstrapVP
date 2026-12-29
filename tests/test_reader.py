"""The reader's lines: whole, in order, and where the page shows them."""

import pymupdf
import pytest

from bvp.reader import LONG_SIDE, read_lines, write_image


@pytest.fixture
def page():
    page = pymupdf.open().new_page()
    page.insert_text((72, 200), "The door", fontsize=11)
    page.insert_text((150, 200), "stay shut.", fontsize=11)
    page.insert_text((118, 200), "SHALL", fontsize=9, fontname="hebo")  # drawn last, another font
    page.insert_text((72, 100), "4.2 Doors", fontsize=14)
    page.insert_text((72, 214), "It opens on request.", fontsize=11)
    return page


def test_words_at_one_height_are_one_line_from_left_to_right(page):
    assert [(line.id, line.text) for line in read_lines(page)] == [
        ("p1-1", "4.2 Doors"),
        ("p1-2", "The door SHALL stay shut."),
        ("p1-3", "It opens on request."),
    ]


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_a_box_lies_where_the_page_shows_the_line(page, turn, tmp_path):
    page.set_rotation(turn)
    write_image(page, tmp_path / "page.png")
    image = pymupdf.Pixmap(tmp_path / "page.png")
    zoom = LONG_SIDE / max(page.rect.width, page.rect.height)
    for line in read_lines(page):
        area = pymupdf.IRect(pymupdf.Rect(line.box) * zoom) & image.irect
        inked = pymupdf.Pixmap(image, 0)
        inked.set_rect(area, (255, 255, 255))
        assert inked.samples != image.samples
        image = inked
    assert image.is_unicolor  # the boxes covered all the ink


def test_the_setting_for_glyph_heights_is_left_as_it_was(page):
    before = pymupdf.TOOLS.set_small_glyph_heights()
    read_lines(page)
    assert pymupdf.TOOLS.set_small_glyph_heights() == before


def test_a_font_that_claims_a_wrong_height_does_not_misplace_the_box():
    boxes = []
    for claims in ((), ("/Ascent 3120", "/Descent -2460")):
        document = pymupdf.open()
        page = document.new_page()
        page.insert_font(fontname="F0", fontbuffer=pymupdf.Font("helv").buffer)
        page.insert_text((72, 200), "The door", fontname="F0")
        for xref in range(1, document.xref_length()):
            if "/FontDescriptor" in (text := document.xref_object(xref, compressed=True)) and "/Ascent" in text:
                for claim in claims:
                    name, value = claim.split()
                    document.xref_set_key(xref, name[1:], value)
        [line] = read_lines(pymupdf.open("pdf", document.tobytes())[0])
        boxes.append(line.box)
    assert boxes[1] == pytest.approx(boxes[0], abs=0.3)
