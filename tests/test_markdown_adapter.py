"""Markdown adapter (pymupdf4llm, marker): one page of parser Markdown -> elements."""

from canary.evaluation.adapters.markdown import elements_from_markdown


def test_an_image_linked_by_an_absolute_path_is_found_after_its_cache_moved(tmp_path):
    (tmp_path / "pictures").mkdir()
    (tmp_path / "pictures" / "p3-0.png").write_bytes(b"png")
    old_link = "/somewhere/else/pymupdf4llm/pictures/p3-0.png"  # written before the move

    [picture] = elements_from_markdown(f"![]({old_link})", 3, image_root=tmp_path)

    assert picture.crop_path == str((tmp_path / "pictures" / "p3-0.png").resolve())


def test_a_link_to_a_missing_image_is_kept_as_a_picture_with_no_crop(tmp_path):
    [picture] = elements_from_markdown("![](gone.png)", 3, image_root=tmp_path)

    assert (picture.kind, picture.crop_path) == ("picture", None)
