"""Conversion profiles: named docling settings, and the pipeline options they build."""

from docling.datamodel.pipeline_options import (
    TableStructureOptions,
    TableStructureV2Options,
)

from canary.conversion.profiles import (
    ADR_0002,
    DEFAULT_PROFILE,
    PROFILES,
    ConversionProfile,
    lever,
    profile_named,
)


def test_the_adr_0002_profile_builds_the_settings_the_parser_comparison_chose():
    options = ADR_0002.pipeline_options()

    assert options.do_ocr is False
    assert options.do_formula_enrichment is True
    assert options.generate_picture_images is True
    assert options.images_scale == 2.0
    assert isinstance(options.table_structure_options, TableStructureOptions)
    assert options.table_structure_options.mode == "accurate"
    assert options.table_structure_options.do_cell_matching is True
    assert options.layout_options.kind == "layout_object_detection"
    assert options.use_reading_order_separators is True
    assert options.heading_hierarchy_options.enabled is False
    assert options.accelerator_options.num_threads == 4


def test_each_lever_reaches_the_pipeline_options():
    options = ConversionProfile(
        table_images=True,
        layout_engine="docling_experimental_table_crops_layout",
        reading_order_separators=False,
        heading_hierarchy=True,
        table_engine="docling_tableformer_v2",
        cell_matching=False,
        num_threads=16,
    ).pipeline_options()

    assert options.generate_table_images is True
    assert options.layout_options.kind == "docling_experimental_table_crops_layout"
    assert options.use_reading_order_separators is False
    assert options.heading_hierarchy_options.enabled is True
    assert isinstance(options.table_structure_options, TableStructureV2Options)
    assert options.table_structure_options.do_cell_matching is False
    assert options.accelerator_options.num_threads == 16


def test_every_sweep_profile_changes_exactly_one_lever_from_its_base():
    names = {p.name for p in PROFILES}

    for named in PROFILES:
        if named.base is not None:
            assert named.base in names, named.name
            assert len(lever(named)) == 1, named.name


def test_the_sweep_starts_from_adr_0002_and_covers_the_tickets_levers():
    [root] = [p for p in PROFILES if p.base is None]
    changed = {name for named in PROFILES for name in lever(named)}

    assert root.profile == ADR_0002
    assert changed == {
        "formula_enrichment",
        "num_threads",
        "table_images",
        "layout_engine",
        "reading_order_separators",
        "heading_hierarchy",
        "table_engine",
        "cell_matching",
    }


def test_the_default_profile_is_adr_0002_with_table_images_and_16_threads():
    default = profile_named(DEFAULT_PROFILE).profile

    assert default.levers_changed_from(ADR_0002) == {"table_images", "num_threads"}
    assert (default.table_images, default.num_threads) == (True, 16)
