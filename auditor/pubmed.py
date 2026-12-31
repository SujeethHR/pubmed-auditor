"""Finder: search PubMed and fetch article records through NCBI E-utilities."""

import xml.etree.ElementTree as ET
from dataclasses import dataclass

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
TIMEOUT_SECONDS = 30
# NCBI allows 3 requests per second per IP address, and cloud hosts share theirs.
RATE_LIMIT_RETRY = Retry(total=5, backoff_factor=1, status_forcelist=[429], raise_on_status=False)


@dataclass(frozen=True)
class Article:
    pmid: str
    title: str
    authors: str
    journal: str
    published: str
    abstract: str
    retracted: bool
    pmcid: str  # Empty when the article is not in PubMed Central.

    @property
    def url(self) -> str:
        return f"https://pubmed.ncbi.nlm.nih.gov/{self.pmid}/"


@dataclass(frozen=True)
class SearchResult:
    total: int
    articles: list[Article]


def build_query(terms: list[str]) -> str:
    """OR the terms together and keep only records that have an abstract to audit."""
    if not terms:
        raise ValueError("Add at least one search term.")
    return f"({' OR '.join(f'({term})' for term in terms)}) AND hasabstract"


def search(terms: list[str], days: int, limit: int) -> SearchResult:
    """Return the newest matching articles published in the last `days` days."""
    total, pmids = _find_pmids(build_query(terms), days, limit)
    articles = _fetch_articles(pmids) if pmids else []
    return SearchResult(total=total, articles=articles)


def find_article(term: str) -> Article:
    """Return the one article that a query for an article ID matches."""
    total, pmids = _find_pmids(term, days=None, limit=1)
    articles = _fetch_articles(pmids) if total == 1 else []
    if not articles:
        raise ValueError(f"PubMed has no single article for {term}. Check the link, or upload the PDF.")
    return articles[0]


def _find_pmids(query: str, days: int | None, limit: int) -> tuple[int, list[str]]:
    response = get_eutils(
        "esearch.fcgi",
        term=query,
        datetype="pdat",
        reldate=days,
        retmax=limit,
        sort="pub_date",
        retmode="json",
    )
    result = response.json()["esearchresult"]
    if "ERROR" in result:
        raise ValueError(f"PubMed rejected the search: {result['ERROR']}")
    return int(result["count"]), result["idlist"]


def _fetch_articles(pmids: list[str]) -> list[Article]:
    return parse_articles(get_eutils("efetch.fcgi", id=",".join(pmids), retmode="xml").content)


def get_eutils(endpoint: str, **params) -> requests.Response:
    """Call E-utilities. The database is PubMed unless `db` says otherwise."""
    with requests.Session() as session:
        session.mount(EUTILS, HTTPAdapter(max_retries=RATE_LIMIT_RETRY))
        response = session.get(
            f"{EUTILS}/{endpoint}",
            params={"db": "pubmed", "tool": "pubmed_auditor", **params},
            timeout=TIMEOUT_SECONDS,
        )
    response.raise_for_status()
    return response


def parse_articles(xml: bytes) -> list[Article]:
    return [_parse_article(node) for node in ET.fromstring(xml).iter("PubmedArticle")]


def _parse_article(node: ET.Element) -> Article:
    citation = node.find("MedlineCitation")
    article = citation.find("Article")
    types = {_text(item) for item in article.iter("PublicationType")}
    return Article(
        pmid=_text(citation.find("PMID")),
        title=_text(article.find("ArticleTitle")),
        authors=_authors(article),
        journal=_text(article.find("Journal/Title")),
        published=_published(article),
        abstract=_abstract(article),
        retracted="Retracted Publication" in types,
        pmcid=_text(node.find("PubmedData/ArticleIdList/ArticleId[@IdType='pmc']")),
    )


def _text(node: ET.Element | None) -> str:
    """Flatten a node to text, including inline markup such as <i> and <sup>."""
    return "" if node is None else " ".join("".join(node.itertext()).split())


def _authors(article: ET.Element) -> str:
    names = []
    for author in article.findall("AuthorList/Author"):
        personal = f"{_text(author.find('LastName'))} {_text(author.find('Initials'))}".strip()
        names.append(personal or _text(author.find("CollectiveName")))
    return ", ".join(names)


def _published(article: ET.Element) -> str:
    """Issue date, plus the online date when PubMed records one.

    PubMed matches its date filter on either date, so both are shown.
    """
    issue = article.find("Journal/JournalIssue/PubDate")
    issue_date = " ".join(_text(part) for part in issue)
    online = article.find("ArticleDate")
    if online is None:
        return issue_date
    return f"{issue_date} (online {'-'.join(_text(part) for part in online)})"


def _abstract(article: ET.Element) -> str:
    sections = []
    for node in article.findall("Abstract/AbstractText"):
        label = node.get("Label")
        sections.append(f"{label}: {_text(node)}" if label else _text(node))
    return "\n\n".join(sections)
