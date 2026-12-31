"""Offline tests. Run with: python -m pytest"""

import csv
import io
import json

import pymupdf
import pytest
from docx import Document
from openai.lib._pydantic import to_strict_json_schema

from auditor import report as rpt
from auditor.config import load_provider, provider_names
from auditor.export import to_pdf, to_word
from auditor.link import pubmed_term
from auditor.pdf import extract_text
from auditor.pmc import parse_full_text
from auditor.pubmed import build_query, parse_articles
from auditor.recompute import Proportion, agrees, recompute
from auditor.schema import DESIGN_TOPICS, STATISTICAL_TOPICS, PaperAudit
from auditor.verify import (
    detail_is_verified,
    endpoint_is_verified,
    method_is_verified,
    metric_is_verified,
    sample_size_is_verified,
)

TEXT = (
    "We screened 1,234 women. Sensitivity was 99·1% (95% CI 97.9–99.7) for tri-\nsomy 21. "
    "Women were enrolled at 12 centres. The primary endpoint was sensitivity for trisomy 21 at birth. "
    "Failure rates were compared with Fisher’s exact test. A two-sided P < 0.05 was significant."
)

AUDIT = {
    "study": {
        "design": "Prospective cohort",
        "sample_size_quote": "We screened 1,234 women",
        "sample_size": 1234,
        "population_type": "Unselected",
        "population_detail": "General obstetric population.",
        "follow_up": None,
    },
    "design_details": [
        {
            "source_quote": "Women were enrolled at 12 centres",
            "topic": "Setting and centres",
            "detail": "12 centres",
        }
    ],
    "endpoints": [
        {
            "source_quote": "The primary endpoint was sensitivity for trisomy 21 at birth",
            "role": "Primary",
            "endpoint": "Sensitivity for trisomy 21",
            "measurement": "At birth",
        }
    ],
    "metrics": [
        {
            "source_quote": "Sensitivity was 99.1% (95% CI 97.9-99.7) for trisomy 21",
            "name": "Sensitivity",
            "condition": "Trisomy 21",
            "estimate": "99.1%",
            "confidence_interval": "95% CI 97.9-99.7",
        }
    ],
    "diagnostic_counts": [],
    "statistical_considerations": [
        {
            "source_quote": "A two-sided P < 0.05 was significant",
            "topic": "Significance level",
            "detail": "Two-sided P < 0.05",
        }
    ],
    "statistical_methods": [
        {
            "source_quote": "Failure rates were compared with Fisher's exact test",
            "analysed": "Test failure rates",
            "method": "Fisher's exact test",
        }
    ],
    "primary_caveat": {"category": "Sample size", "explanation": "Few cases | wide interval."},
    "secondary_caveat": None,
    "takeaway": {"finding": "F.", "practice": "P.", "caution": "C."},
}

XML = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article>
<Journal><JournalIssue><PubDate><Year>2027</Year><Month>Feb</Month></PubDate></JournalIssue><Title>J Test</Title></Journal>
<ArticleTitle>Fetal <i>RHD</i> typing</ArticleTitle>
<Abstract><AbstractText Label="AIM">Test it.</AbstractText><AbstractText Label="RESULTS">N<sub>1</sub> = 5.</AbstractText></Abstract>
<AuthorList><Author><LastName>Rao</LastName><Initials>S</Initials></Author><Author><CollectiveName>TEST Group</CollectiveName></Author></AuthorList>
<PublicationTypeList><PublicationType>Retracted Publication</PublicationType></PublicationTypeList>
<ArticleDate><Year>2026</Year><Month>11</Month><Day>06</Day></ArticleDate>
</Article></MedlineCitation><PubmedData>
<ReferenceList><Reference><ArticleIdList><ArticleId IdType="pmc">PMC999</ArticleId></ArticleIdList></Reference></ReferenceList>
<ArticleIdList><ArticleId IdType="pubmed">1</ArticleId><ArticleId IdType="pmc">PMC42</ArticleId></ArticleIdList>
</PubmedData></PubmedArticle></PubmedArticleSet>"""

PMC_XML = b"""<pmc-articleset><article><front><title>Skip me</title></front><body><sec><title>Methods</title>
<p>Significance was P &lt; 0.05<sup><xref ref-type="bibr">12</xref></sup> by
<italic>t</italic> test<inline-formula><tex-math>\\usepackage{x}</tex-math></inline-formula>.</p></sec></body>
<back><ref-list><title>Skip me too</title></ref-list></back><floats-group><table-wrap><label>Table 1</label><caption><p>Counts</p></caption>
<table><tbody><tr><td><p>TP</p></td><td>57</td></tr><tr><td>FP</td><td>62</td></tr></tbody></table></table-wrap></floats-group>
</article></pmc-articleset>"""


@pytest.fixture
def paper() -> PaperAudit:
    return PaperAudit.model_validate(AUDIT)


@pytest.fixture
def report(paper) -> rpt.Report:
    return rpt.Report(rpt.Source("Title", "Cite.", "https://x", "abstract only", TEXT), "test-model", paper)


def test_query_combines_terms():
    assert build_query(["a", "b AND c"]) == "((a) OR (b AND c)) AND hasabstract"
    with pytest.raises(ValueError):
        build_query([])


def test_parse_article():
    article = parse_articles(XML)[0]
    assert article.title == "Fetal RHD typing"
    assert article.authors == "Rao S, TEST Group"
    assert article.published == "2027 Feb (online 2026-11-06)"
    assert article.abstract == "AIM: Test it.\n\nRESULTS: N1 = 5."
    assert article.retracted
    assert article.url == "https://pubmed.ncbi.nlm.nih.gov/1/"
    assert article.pmcid == "PMC42"


@pytest.mark.parametrize(
    "link, term",
    [
        ("https://pubmed.ncbi.nlm.nih.gov/25830321/?from=x", "25830321[pmid]"),
        ("https://www.ncbi.nlm.nih.gov/pubmed/25830321", "25830321[pmid]"),
        ("https://pmc.ncbi.nlm.nih.gov/articles/PMC3531190/#s2", '"PMC3531190"[aid]'),
        (" https://doi.org/10.1056/NEJMoa1407349 ", '"10.1056/NEJMoa1407349"[aid]'),
        ("https://obgyn.onlinelibrary.wiley.com/doi/full/10.1002/pd.5872", '"10.1002/pd.5872"[aid]'),
        ("https://x.org/articles/10.3389/fgene.2020.00001/full", '"10.3389/fgene.2020.00001"[aid]'),
        ("https://link.springer.com/content/pdf/10.1007/s00404-020-1.pdf?a=b", '"10.1007/s00404-020-1"[aid]'),
        ("https://journals.plos.org/plosone/article?id=10.1371/journal.pone.01&type=x", '"10.1371/journal.pone.01"[aid]'),
        ("https://doi.org/10.1016%2FS0140-6736(20)30183-5", '"10.1016/S0140-6736(20)30183-5"[aid]'),
        ("https://www.sciencedirect.com/science/article/pii/S0140673620301835", '"S0140-6736(20)30183-5"[aid]'),
        ("https://www.nature.com/articles/s41586-020-2649-2", '"10.1038/s41586-020-2649-2"[aid]'),
    ],
)
def test_links_become_one_pubmed_query(link, term):
    assert pubmed_term(link) == term


@pytest.mark.parametrize("link", ["", "https://jamanetwork.com/journals/jama/fullarticle/2761044"])
def test_link_without_an_article_id_raises(link):
    with pytest.raises(ValueError, match="No article ID"):
        pubmed_term(link)


def test_full_text_keeps_tables_and_separates_superscripts():
    assert parse_full_text(PMC_XML) == (
        "Methods\n\nSignificance was P < 0.05^12 by t test.\n\nTable 1 Counts\n\nTP | 57 |\nFP | 62 |"
    )
    assert parse_full_text(b"<pmc-articleset><article><front/></article></pmc-articleset>") == ""


def test_true_values_are_verified_despite_typography(paper):
    assert metric_is_verified(paper.metrics[0], TEXT)
    assert sample_size_is_verified(paper.study, TEXT)


@pytest.mark.parametrize(
    "change",
    [
        {"estimate": "98.1%"},
        {"confidence_interval": "95% CI 90.0-99.7"},
        {"source_quote": "Sensitivity was 99.1% (95% CI 97.9-99.7) for trisomy 18"},
        {"source_quote": ""},
    ],
)
def test_wrong_values_are_flagged(paper, change):
    assert not metric_is_verified(paper.metrics[0].model_copy(update=change), TEXT)


def test_statistics_are_verified_despite_typography(paper):
    assert detail_is_verified(paper.statistical_considerations[0], TEXT)
    assert detail_is_verified(paper.design_details[0], TEXT)
    assert endpoint_is_verified(paper.endpoints[0], TEXT)
    assert method_is_verified(paper.statistical_methods[0], TEXT)


def test_wrong_statistics_are_flagged(paper):
    consideration, method = paper.statistical_considerations[0], paper.statistical_methods[0]
    assert not detail_is_verified(consideration.model_copy(update={"detail": "P < 0.01"}), TEXT)
    assert not detail_is_verified(consideration.model_copy(update={"source_quote": "", "detail": "None"}), TEXT)
    assert not method_is_verified(method.model_copy(update={"method": "Chi-square test"}), TEXT)
    assert not method_is_verified(method.model_copy(update={"method": ""}), TEXT)


@pytest.mark.parametrize(
    "change",
    [
        {"role": "Secondary"},
        {"measurement": "At 28 days"},
        {"source_quote": "The primary endpoint was specificity for trisomy 21 at birth"},
    ],
)
def test_wrong_endpoints_are_flagged(paper, change):
    assert not endpoint_is_verified(paper.endpoints[0].model_copy(update=change), TEXT)


def test_missing_primary_endpoint_is_stated(report):
    assert [row["Role"] for row in rpt.endpoint_rows(report)] == ["Primary"]
    secondary = report.audit.endpoints[0].model_copy(update={"role": "Secondary"})
    audit = report.audit.model_copy(update={"endpoints": [secondary]})
    rows = rpt.endpoint_rows(rpt.Report(report.source, report.model, audit))
    assert [(row["Role"], row["Endpoint"]) for row in rows] == [
        ("Primary", "Not reported"),
        ("Secondary", "Sensitivity for trisomy 21"),
    ]


def test_unreported_topics_are_stated(report):
    details = {row["Topic"]: row["Detail"] for row in rpt.consideration_rows(report)}
    assert list(details) == list(STATISTICAL_TOPICS)
    assert details["Significance level"] == "Two-sided P < 0.05"
    assert details["Missing data"] == "Not reported"
    design = {row["Topic"]: row["Detail"] for row in rpt.design_rows(report)}
    assert list(design) == list(DESIGN_TOPICS)
    assert design["Blinding"] == "Not reported"


def test_schema_uses_only_keywords_every_provider_accepts():
    schema = json.dumps(to_strict_json_schema(PaperAudit))
    for keyword in ("default", "minItems", "maxItems", "minimum", "maximum", "oneOf"):
        assert f'"{keyword}"' not in schema


def test_missing_metrics_are_stated(report):
    rows = rpt.metric_rows(report)
    assert [row["Estimate"] for row in rows] == ["99.1%", "Not reported", "Not reported", "Not reported"]


def test_exports(report):
    markdown = rpt.to_markdown([report, report])
    assert "| Sensitivity | Trisomy 21 | 99.1% | 95% CI 97.9-99.7 | Number found in source |" in markdown
    assert "| Test failure rates | Fisher's exact test | Quote found in source |" in markdown
    rows = list(csv.DictReader(io.StringIO(rpt.to_csv([report, report]).decode("utf-8-sig"))))
    assert len(rows) == 2
    assert rows[0]["Sensitivity"] == "Trisomy 21: 99.1% (95% CI 97.9-99.7)"
    assert rows[0]["PPV"] == "Not reported"
    assert rows[0]["Study endpoints"] == "Primary: Sensitivity for trisomy 21"
    assert rows[0]["Statistical methods"] == "Test failure rates: Fisher's exact test"
    assert rows[0]["Sample size"] == "1,234 (Number found in source)"
    assert rows[0]["Values to check manually"] == "0"


def with_awkward_text(report: rpt.Report) -> rpt.Report:
    source = rpt.Source("A \x0ctitle <b> & χ² ≤ 0.05", "Cite.", "https://x", "abstract only", "Nothing here.")
    return rpt.Report(source, report.model, report.audit)


def test_word_export_holds_every_section(report):
    document = Document(io.BytesIO(to_word([with_awkward_text(report), report])))
    text = [paragraph.text for paragraph in document.paragraphs]
    assert text[0] == "A title <b> & χ² ≤ 0.05"
    assert [line for line in text if line in {section.heading for section in rpt.sections(report)}] == [
        section.heading for section in rpt.sections(report)
    ] * 2
    cells = [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    assert "Fisher's exact test" in cells
    assert "CHECK MANUALLY" in cells


def test_pdf_export_holds_every_section(report):
    data = to_pdf([with_awkward_text(report), report])
    with pymupdf.open(stream=data, filetype="pdf") as document:
        text = " ".join(" ".join(page.get_text() for page in document).split())
    assert "A title <b> & χ² ≤ 0.05" in text
    assert "Sensitivity for trisomy 21" in text
    for section in rpt.sections(report):
        assert text.count(section.heading) >= 2
    assert len(data) < 1_000_000


def test_pdf_never_strands_a_heading(report):
    headings = {section.heading for section in rpt.sections(report)}
    for length in range(0, 6000, 150):
        source = rpt.Source("T", "word " * (length // 5), "", "abstract only", TEXT)
        data = to_pdf([rpt.Report(source, "m", report.audit)])
        with pymupdf.open(stream=data, filetype="pdf") as document:
            for page in document:
                assert page.get_text().strip().splitlines()[-1].strip() not in headings


def test_pdf_text():
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "Sensitivity 99.1%")
    assert extract_text(document.tobytes()) == "Sensitivity 99.1%"
    blank = pymupdf.open()
    blank.new_page()
    with pytest.raises(ValueError, match="OCR"):
        extract_text(blank.tobytes())


def test_wilson_matches_published_example():
    """Newcombe 1998, Statistics in Medicine: 81/263 gives 0.2553 to 0.3662."""
    assert Proportion(81, 263).wilson_percent == pytest.approx((25.53, 36.62), abs=0.01)
    assert Proportion(20, 20).wilson_percent[1] == 100
    assert Proportion(0, 20).wilson_percent[0] == 0


def test_missing_cells_are_derived():
    results = recompute({"Total": 350, "Affected": 23, "FP": 0, "FN": 0})
    assert results["Sensitivity"] == Proportion(23, 23)
    assert results["Specificity"] == Proportion(327, 327)
    assert set(recompute({"TP": 57, "FP": 62})) == {"PPV"}
    assert recompute({"TP": 5}) == {}
    assert recompute({}) == {}


@pytest.mark.parametrize("counts", [{"TP": 9, "FN": 2, "Affected": 10}, {"TP": 11, "Affected": 10}])
def test_contradictory_counts_raise(counts):
    with pytest.raises(ValueError, match="add up"):
        recompute(counts)


@pytest.mark.parametrize(
    "reported, expected",
    [("47.9%", True), ("47·9%", True), ("0.479", True), ("48%", True), ("47.8%", True), ("47.7%", False), ("48.0%", False)],
)
def test_agreement_uses_printed_precision(reported, expected):
    assert agrees(reported, Proportion(57, 119)) is expected


def report_with_counts(estimate: str, true_positives: int) -> rpt.Report:
    text = f"Of 119 cases, 57 were true positives and 62 were false positives (PPV {estimate}). No false negatives."
    audit = AUDIT | {
        "metrics": [
            {"source_quote": f"PPV {estimate}", "name": "PPV", "condition": "22q11.2",
             "estimate": estimate, "confidence_interval": None}
        ],
        "diagnostic_counts": [
            {"condition": "22q11.2", "counts": [
                {"source_quote": "57 were true positives", "kind": "TP", "value": true_positives},
                {"source_quote": "62 were false positives", "kind": "FP", "value": 62},
                {"source_quote": "No false negatives", "kind": "FN", "value": 0},
            ]}
        ],
    }
    return rpt.Report(rpt.Source("T", "", "", "abstract only", text), "m", PaperAudit.model_validate(audit))


@pytest.mark.parametrize("estimate, check", [("47.9%", "Agrees"), ("57.9%", "DIFFERS")])
def test_recomputed_values_are_compared(estimate, check):
    rows = {row["Metric"]: row for row in rpt.recomputed_rows(report_with_counts(estimate, 57))}
    assert rows["PPV"]["Counts"] == "57/119"
    assert rows["PPV"]["Check"] == check
    assert rows["Sensitivity"]["Counts"] == "57/57"


def test_unverified_counts_are_not_used():
    rows = rpt.recomputed_rows(report_with_counts("47.9%", 58))
    assert len(rows) == 1
    assert rows[0]["Check"].startswith("CHECK MANUALLY")


def test_providers_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDERS", "MYLAB, OTHER")
    monkeypatch.setenv("MYLAB_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("MYLAB_MODEL", "my-model")
    monkeypatch.setenv("MYLAB_MAX_OUTPUT_TOKENS", "900")
    monkeypatch.setenv("MYLAB_API_KEY", "secret-value")
    assert provider_names() == ["MYLAB", "OTHER"]
    provider = load_provider("MYLAB")
    assert (provider.model, provider.max_output_tokens) == ("my-model", 900)
    assert "secret-value" not in repr(provider)


def test_missing_setting_names_the_variable(monkeypatch):
    monkeypatch.setenv("OTHER_BASE_URL", "")
    with pytest.raises(ValueError, match="OTHER_BASE_URL"):
        load_provider("OTHER")
