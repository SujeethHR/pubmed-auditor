"""Turn a pasted article link into a PubMed search for that one article.

Only the link itself is read. Publisher pages are never opened, because most
of them block automated requests.
"""

import re
from urllib.parse import unquote

PMID = re.compile(r"(?:pubmed\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pubmed)/(\d+)", re.IGNORECASE)
PMCID = re.compile(r"PMC\d+", re.IGNORECASE)
DOI = re.compile(r"10\.\d{4,9}/[^\s?#&\"]+")
DOI_PAGE_SUFFIX = re.compile(r"(?:/(?:full|fulltext|full-text|abstract|pdf|epdf|meta)|\.pdf|[./])+$", re.IGNORECASE)
# Publisher ID in ScienceDirect, Cell Press, Lancet and AJOG links, with or without punctuation.
PII = re.compile(r"(S\d{4})-?(\d{3}[\dX])\(?(\d{2})\)?(\d{5})-?([\dX])", re.IGNORECASE)
NATURE = re.compile(r"nature\.com/articles/([\w-]+)", re.IGNORECASE)


def pubmed_term(link: str) -> str:
    """Return the PubMed query for the ID inside the link. Raise if the link holds none."""
    link = unquote(link.strip())
    if match := PMID.search(link):
        return f"{match[1]}[pmid]"
    return f'"{_article_id(link)}"[aid]'


def _article_id(link: str) -> str:
    if match := PMCID.search(link):
        return match[0].upper()
    if match := DOI.search(link):
        return DOI_PAGE_SUFFIX.sub("", match[0])
    if match := PII.search(link):
        serial, issue, year, number, check = match.groups()
        return f"{serial}-{issue}({year}){number}-{check}".upper()
    if match := NATURE.search(link):
        return f"10.1038/{match[1]}"
    raise ValueError("No article ID in this link. Paste the paper's DOI link (https://doi.org/...) or its PubMed link.")
