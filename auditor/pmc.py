"""Fetch the full text of an article from PubMed Central (PMC)."""

import re
import xml.etree.ElementTree as ET

from auditor.pubmed import get_eutils

TEXT_SECTIONS = ("body", "floats-group")  # Author manuscripts keep their tables in floats-group.
LATEX_SOURCE = "tex-math"
CELLS = ("td", "th")
# "^" keeps a superscript apart from the number before it: 0.05^12 is not 0.0512.
OPENINGS = {"sup": "^"}
ENDINGS = {"title": "\n\n", "p": "\n\n", "table": "\n", "tr": "\n", "label": " ", "break": " "}


def fetch_full_text(pmcid: str) -> str:
    """Return the article text with its tables, or "" when the publisher does not let PMC share it."""
    return parse_full_text(get_eutils("efetch.fcgi", db="pmc", id=pmcid.removeprefix("PMC"), retmode="xml").content)


def parse_full_text(xml: bytes) -> str:
    root = ET.fromstring(xml)
    text = "".join(_flatten(node) for name in TEXT_SECTIONS for node in root.findall(f"article/{name}"))
    lines = "\n".join(line.strip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", lines).strip()


def _flatten(node: ET.Element) -> str:
    if node.tag == LATEX_SOURCE:
        return ""
    inner = _collapse(node.text) + "".join(_flatten(child) + _collapse(child.tail) for child in node)
    if node.tag in CELLS:
        return f"{_collapse(inner).strip()} | "
    return OPENINGS.get(node.tag, "") + inner + ENDINGS.get(node.tag, "")


def _collapse(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "")
