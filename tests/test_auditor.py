"""Offline tests. Run with: python -m pytest"""

import csv
import io
import json

import pymupdf
import pytest
from openai.lib._pydantic import to_strict_json_schema

from auditor import report as rpt
from auditor.config import load_provider, provider_names
from auditor.pdf import extract_text
from auditor.pubmed import build_query, parse_articles
from auditor.recompute import Proportion, agrees, recompute
from auditor.schema import PaperAudit
from auditor.verify import metric_is_verified, sample_size_is_verified

TEXT = "We screened 1,234 women. Sensitivity was 99·1% (95% CI 97.9–99.7) for tri-\nsomy 21."

AUDIT = {
    "study": {
        "design": "Prospective cohort",
        "sample_size_quote": "We screened 1,234 women",
        "sample_size": 1234,
        "population_type": "Unselected",
        "population_detail": "General obstetric population.",
        "follow_up": None,
    },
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
</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""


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
    rows = list(csv.DictReader(io.StringIO(rpt.to_csv([report, report]).decode("utf-8-sig"))))
    assert len(rows) == 2
    assert rows[0]["Sensitivity"] == "Trisomy 21: 99.1% (95% CI 97.9-99.7)"
    assert rows[0]["PPV"] == "Not reported"
    assert rows[0]["Sample size"] == "1,234 (Number found in source)"
    assert rows[0]["Values to check manually"] == "0"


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
