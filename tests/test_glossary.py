"""Glossary detection and rendering from verified Clause bundles."""

from bvp.mining.bundles import BundleBlock, BundleClause, ClauseBundle
from bvp.mining.glossary import build_glossary
from specification_profiles import ISO


def block(markdown: str, kind: str = "text") -> BundleBlock:
    return BundleBlock(kind=kind, markdown=markdown, page=1, informative=False)  # type: ignore[arg-type]


def clause(clause_id: str, title: str, *blocks: BundleBlock) -> ClauseBundle:
    return ClauseBundle(
        clause=BundleClause(
            clause_id=clause_id,
            title=title,
            page_start=1,
            page_end=1,
            blocks=list(blocks),
            figures=[],
            subclauses=[],
        )
    )


def test_glossary_collects_terms_definitions_and_abbreviation_tables():
    bundles = {
        "3": clause("3", "Terms and definitions", block("Introduction.")),
        "3.1": clause("3.1", "door", block("A movable barrier.")),
        "4": clause(
            "4", "Symbols and abbreviated terms",
            block("| ACK | acknowledgement |", kind="table"),
        ),
        "6": clause("6", "Rules", block("The door shall close.")),
    }

    glossary = build_glossary(bundles, ISO)

    assert glossary.available
    assert glossary.clauses == ("3", "3.1", "4")
    assert glossary.headings == ("3", "4")
    assert "A movable barrier." in glossary.markdown
    assert "| ACK | acknowledgement |" in glossary.markdown
    assert "The door shall close." not in glossary.markdown
    assert "# Glossary (context only, never cite)" in glossary.markdown
    assert glossary.fingerprint and len(glossary.fingerprint) == 16


def test_a_profile_can_override_the_glossary_headings():
    bundles = {
        "1": clause("1", "Vocabulary", block("A door is a barrier.")),
        "3": clause("3", "Terms and definitions", block("Not this one.")),
    }
    profile = ISO.model_copy(update={"glossary_headings": [r"Vocabulary"]})

    glossary = build_glossary(bundles, profile)

    assert glossary.headings == ("1",)
    assert "A door is a barrier." in glossary.markdown
    assert "Not this one." not in glossary.markdown


def test_a_document_without_a_glossary_has_none():
    bundles = {
        "6": clause("6", "Rules", block("The door shall close.")),
        "A.1": clause("A.1", "Definition", block("Not a glossary Clause.")),
    }

    glossary = build_glossary(bundles, ISO)

    assert not glossary.available and glossary.markdown == ""
