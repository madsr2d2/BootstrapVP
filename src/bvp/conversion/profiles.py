"""Conversion profiles: named sets of docling settings.

A profile is recorded beside each conversion it produced, so the output can be
reproduced. ``PROFILES`` is the sweep Conversion scoring scores (issue #2): every entry but
the first changes exactly one lever on top of its ``base``, so each score change has
one cause.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from pydantic import BaseModel

if TYPE_CHECKING:
    from docling.datamodel.pipeline_options import PdfPipelineOptions


class ConversionProfile(BaseModel, frozen=True):
    """docling settings; OCR is always off.

    Field defaults are ADR 0002's choices. The default profile for Conversion is
    ``DEFAULT_PROFILE`` (ADR 0003), which adds table images and 16 threads.
    """

    formula_enrichment: bool = True
    table_images: bool = False
    """Crop an image of every table: the crop of a drawing docling reads as one (ADR 0008)."""
    layout_engine: str = "layout_object_detection"
    reading_order_separators: bool = True
    heading_hierarchy: bool = False
    table_engine: str = "docling_tableformer"
    cell_matching: bool = True
    num_threads: int = 4

    def levers_changed_from(self, other: ConversionProfile) -> set[str]:
        return {
            name
            for name in type(self).model_fields
            if getattr(self, name) != getattr(other, name)
        }

    def pipeline_options(self) -> PdfPipelineOptions:
        from docling.datamodel.accelerator_options import AcceleratorOptions
        from docling.datamodel.pipeline_options import (
            BaseLayoutOptions,
            BaseTableStructureOptions,
            HeadingHierarchyOptions,
            PdfPipelineOptions,
            TableFormerMode,
        )
        from docling.models.factories import get_layout_factory, get_table_structure_factory

        table_kwargs: dict = {}
        if self.table_engine == "docling_tableformer":
            table_kwargs = {
                "mode": TableFormerMode.ACCURATE,
                "do_cell_matching": self.cell_matching,
            }
        elif self.table_engine == "docling_tableformer_v2":
            table_kwargs = {"do_cell_matching": self.cell_matching}

        options = PdfPipelineOptions(
            accelerator_options=AcceleratorOptions(num_threads=self.num_threads, device="cpu"),
            do_ocr=False,
            do_table_structure=True,
            table_structure_options=cast(
                BaseTableStructureOptions,
                get_table_structure_factory().create_options(self.table_engine, **table_kwargs),
            ),
            layout_options=cast(
                BaseLayoutOptions, get_layout_factory().create_options(self.layout_engine)
            ),
            use_reading_order_separators=self.reading_order_separators,
            heading_hierarchy_options=HeadingHierarchyOptions(enabled=self.heading_hierarchy),
            do_formula_enrichment=self.formula_enrichment,
            generate_picture_images=True,
            images_scale=2.0,
        )
        # Deprecated in favour of page images + TableItem.get_image(), but it is the
        # switch that stores each table's crop in the saved document.
        options.generate_table_images = self.table_images
        return options


class NamedProfile(BaseModel, frozen=True):
    name: str
    profile: ConversionProfile
    base: str | None = None
    """The profile this one changes one lever of; None for the sweep's starting point."""


ADR_0002 = ConversionProfile()
_ADR_0002_THREADS16 = ADR_0002.model_copy(update={"num_threads": 16})
# The Figure lever, and the default (ADR 0003): the sweep's remaining levers are each
# tried on top of it.
DEFAULT_PROFILE = "docling-table-images"
_DEFAULT = _ADR_0002_THREADS16.model_copy(update={"table_images": True})


def _on_default(name: str, **lever) -> NamedProfile:
    return NamedProfile(name=name, profile=_DEFAULT.model_copy(update=lever), base=DEFAULT_PROFILE)


PROFILES = [
    NamedProfile(name="docling-formula", profile=ADR_0002),
    NamedProfile(
        name="docling",
        profile=ADR_0002.model_copy(update={"formula_enrichment": False}),
        base="docling-formula",
    ),
    NamedProfile(name="docling-threads16", profile=_ADR_0002_THREADS16, base="docling-formula"),
    NamedProfile(name=DEFAULT_PROFILE, profile=_DEFAULT, base="docling-threads16"),
    _on_default(
        "docling-table-crops-layout", layout_engine="docling_experimental_table_crops_layout"
    ),
    _on_default("docling-no-separators", reading_order_separators=False),
    _on_default("docling-heading-hierarchy", heading_hierarchy=True),
    _on_default("docling-tableformer-v2", table_engine="docling_tableformer_v2"),
    _on_default("docling-no-cell-matching", cell_matching=False),
]


def profile_named(name: str) -> NamedProfile:
    return next(p for p in PROFILES if p.name == name)


def lever(named: NamedProfile) -> dict[str, object]:
    """The settings this profile changes on its base; empty for the sweep's start."""
    if named.base is None:
        return {}
    base = profile_named(named.base).profile
    changed = named.profile.levers_changed_from(base)
    return {name: getattr(named.profile, name) for name in sorted(changed)}
