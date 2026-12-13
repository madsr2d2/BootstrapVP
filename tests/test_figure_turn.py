"""A Figure printed sideways is turned upright, whichever side it lies on."""

import pymupdf
import pytest

from canary.conversion.figure_turn import turn_image, upright_turn

LABELS = ["Arbitration field", "Control field", "Data field", "Door closed", "Lamp dark"]


@pytest.fixture
def figure(tmp_path):
    """A wide drawing with labels, lying on its side by ``turned`` degrees clockwise."""

    def draw(turned: int, labels=LABELS):
        with pymupdf.open() as document:
            page = document.new_page(width=600, height=200)
            for n, label in enumerate(labels):
                x = 20 + n * 115
                page.draw_rect(pymupdf.Rect(x, 60, x + 110, 120))
                page.insert_text((x + 8, 95), label, fontsize=12)
            path = tmp_path / f"{turned}.png"
            page.get_pixmap(dpi=220).save(path)
        if turned:
            turn_image(path, turned)
        return path

    return draw


@pytest.mark.parametrize(("printed", "turn"), [(0, 0), (90, 270), (270, 90)])
def test_the_turn_that_makes_the_labels_read(figure, printed, turn):
    assert upright_turn(figure(printed)) == turn


def test_a_figure_without_labels_stays_as_printed(figure):
    assert upright_turn(figure(90, labels=["", ""])) == 0


def test_a_wide_drawing_with_labels_written_upwards_is_not_sideways(tmp_path):
    """As a row of narrow fields is drawn. Turning it would swap its top and bottom for sides."""
    with pymupdf.open() as document:
        page = document.new_page(width=600, height=160)
        for n, label in enumerate(LABELS * 2):
            page.draw_rect(pymupdf.Rect(20 + n * 50, 20, 60 + n * 50, 140))
            page.insert_text((45 + n * 50, 135), label, fontsize=12, rotate=90)
        path = tmp_path / "fields.png"
        page.get_pixmap(dpi=220).save(path)

    assert upright_turn(path) == 0


def test_turning_there_and_back_leaves_the_picture_unchanged(figure):
    path = figure(0)
    before = pymupdf.Pixmap(str(path))
    turn_image(path, 90)
    assert (pymupdf.Pixmap(str(path)).width, pymupdf.Pixmap(str(path)).height) == (before.height, before.width)
    turn_image(path, 270)
    assert pymupdf.Pixmap(str(path)).samples == before.samples
