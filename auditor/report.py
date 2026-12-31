"""One audited paper, its sections, and the Markdown and CSV exports."""

import csv
import io
from dataclasses import dataclass, field

from auditor.recompute import FORMULAS, Proportion, agrees, recompute
from auditor.schema import (
    DESIGN_TOPICS,
    METRIC_NAMES,
    STATISTICAL_TOPICS,
    DesignDetail,
    DiagnosticCounts,
    Endpoint,
    Metric,
    PaperAudit,
    StatisticalConsideration,
)
from auditor.verify import (
    count_is_verified,
    detail_is_verified,
    endpoint_is_verified,
    method_is_verified,
    metric_is_verified,
    sample_size_is_verified,
)

NOT_REPORTED = "Not reported"
VERIFIED = "Number found in source"
QUOTED = "Quote found in source"
UNVERIFIED = "CHECK MANUALLY"
AGREES = "Agrees"
DIFFERS = "DIFFERS"
NO_COUNTS = "Not enough counts printed to recompute any metric."
NO_METHODS = "No statistical method is named in this text."


@dataclass(frozen=True)
class Source:
    """The text that was audited and where it came from."""

    title: str
    citation: str
    url: str
    scope: str
    text: str


@dataclass(frozen=True)
class Report:
    source: Source
    model: str
    audit: PaperAudit


@dataclass(frozen=True)
class Section:
    """One part of an audit. The app and every document export draw these in order."""

    heading: str
    bullets: list[str] = field(default_factory=list)
    rows: list[dict[str, str]] = field(default_factory=list)
    note: str = ""  # Shown when there is nothing to list.


def source_lines(report: Report) -> list[str]:
    source = report.source
    lines = [source.citation, source.url, f"Audited from: {source.scope}. Model: {report.model}."]
    return [line for line in lines if line]


def sections(report: Report) -> list[Section]:
    study = report.audit.study
    cohort = [
        f"Design: {study.design}",
        f"Sample size (N): {sample_size(report)}",
        f"Population: {study.population_type}. {study.population_detail}",
        f"Follow-up and attrition: {study.follow_up or NOT_REPORTED}",
    ]
    methods = method_rows(report)
    recomputed = recomputed_rows(report)
    return [
        Section("Clinical takeaway", bullets=takeaways(report)),
        Section("Study design and cohort", bullets=cohort, rows=design_rows(report)),
        Section("Study endpoints", rows=endpoint_rows(report)),
        Section("Statistical considerations", rows=consideration_rows(report)),
        Section("What was analysed, and how", rows=methods, note="" if methods else NO_METHODS),
        Section("Key metrics", rows=metric_rows(report)),
        Section("Recomputed from printed counts", rows=recomputed, note="" if recomputed else NO_COUNTS),
        Section("Methodological caveats", bullets=caveats(report)),
    ]


def sample_size(report: Report) -> str:
    """N with its source check, e.g. '1,234 (Number found in source)'."""
    study = report.audit.study
    if study.sample_size is None:
        return NOT_REPORTED
    return f"{study.sample_size:,} ({_label(sample_size_is_verified(study, report.source.text))})"


def metric_rows(report: Report) -> list[dict[str, str]]:
    """One row per reported metric, plus a row for each metric that is missing."""
    rows = []
    for name in METRIC_NAMES:
        found = [metric for metric in report.audit.metrics if metric.name == name]
        rows += [_metric_row(metric, report.source.text) for metric in found] or [_missing_row(name)]
    return rows


def recomputed_rows(report: Report) -> list[dict[str, str]]:
    """Metrics rebuilt from printed counts, set beside what the paper reported."""
    rows = []
    for group in report.audit.diagnostic_counts:
        rows += _recomputed_group(group, report)
    return rows


def design_rows(report: Report) -> list[dict[str, str]]:
    return _topic_rows(DESIGN_TOPICS, report.audit.design_details, report.source.text)


def endpoint_rows(report: Report) -> list[dict[str, str]]:
    """Every stated endpoint, plus a row saying so when no primary endpoint is stated."""
    endpoints = report.audit.endpoints
    rows = [_endpoint_row(item, report.source.text) for item in endpoints]
    if any(item.role == "Primary" for item in endpoints):
        return rows
    return [_missing_primary_endpoint(), *rows]


def consideration_rows(report: Report) -> list[dict[str, str]]:
    return _topic_rows(STATISTICAL_TOPICS, report.audit.statistical_considerations, report.source.text)


def method_rows(report: Report) -> list[dict[str, str]]:
    """What was analysed, and with which statistical method."""
    return [
        {
            "What was analysed": item.analysed,
            "Statistical method": item.method,
            "Source check": _label(method_is_verified(item, report.source.text), QUOTED),
            "Source quote": item.source_quote,
        }
        for item in report.audit.statistical_methods
    ]


def caveats(report: Report) -> list[str]:
    found = [report.audit.primary_caveat, report.audit.secondary_caveat]
    return [f"{caveat.category}: {caveat.explanation}" for caveat in found if caveat]


def takeaways(report: Report) -> list[str]:
    takeaway = report.audit.takeaway
    return [takeaway.finding, takeaway.practice, takeaway.caution]


def to_markdown(reports: list[Report]) -> str:
    return "\n\n---\n\n".join(_markdown_section(report) for report in reports) + "\n"


def to_csv(reports: list[Report]) -> bytes:
    """One row per paper. The BOM makes Excel read the file as UTF-8."""
    rows = [_csv_row(report) for report in reports]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


def _label(verified: bool, passed: str = VERIFIED) -> str:
    return passed if verified else UNVERIFIED


def _topic_rows(
    topics: tuple[str, ...], items: list[DesignDetail] | list[StatisticalConsideration], text: str
) -> list[dict[str, str]]:
    """One row per reported topic, plus a row for each topic the text leaves out."""
    rows = []
    for topic in topics:
        rows += [_topic_row(item, text) for item in items if item.topic == topic] or [_missing_topic(topic)]
    return rows


def _topic_row(item: DesignDetail | StatisticalConsideration, text: str) -> dict[str, str]:
    return {
        "Topic": item.topic,
        "Detail": item.detail,
        "Source check": _label(detail_is_verified(item, text), QUOTED),
        "Source quote": item.source_quote,
    }


def _missing_topic(topic: str) -> dict[str, str]:
    return {"Topic": topic, "Detail": NOT_REPORTED, "Source check": "", "Source quote": ""}


def _endpoint_row(item: Endpoint, text: str) -> dict[str, str]:
    return {
        "Role": item.role,
        "Endpoint": item.endpoint,
        "How and when measured": item.measurement or NOT_REPORTED,
        "Source check": _label(endpoint_is_verified(item, text), QUOTED),
        "Source quote": item.source_quote,
    }


def _missing_primary_endpoint() -> dict[str, str]:
    return {
        "Role": "Primary",
        "Endpoint": NOT_REPORTED,
        "How and when measured": "",
        "Source check": "",
        "Source quote": "",
    }


def _metric_row(metric: Metric, text: str) -> dict[str, str]:
    return {
        "Metric": metric.name,
        "Condition": metric.condition,
        "Estimate": metric.estimate,
        "Confidence interval": metric.confidence_interval or NOT_REPORTED,
        "Source check": _label(metric_is_verified(metric, text)),
        "Source quote": metric.source_quote,
    }


def _recomputed_group(group: DiagnosticCounts, report: Report) -> list[dict[str, str]]:
    if not all(count_is_verified(count, report.source.text) for count in group.counts):
        return [_problem_row(group.condition, f"{UNVERIFIED}: a count was not found in the source")]
    try:
        results = recompute(_unique_counts(group))
    except ValueError as error:
        return [_problem_row(group.condition, f"{UNVERIFIED}: {error}")]
    return [
        _recomputed_row(group.condition, name, results[name], metric)
        for name in FORMULAS
        if name in results
        for metric in _reported(report, group.condition, name) or [None]
    ]


def _unique_counts(group: DiagnosticCounts) -> dict[str, int]:
    counts: dict[str, int] = {}
    for count in group.counts:
        if counts.setdefault(count.kind, count.value) != count.value:
            raise ValueError(f"Two different values were extracted for {count.kind}.")
    return counts


def _reported(report: Report, condition: str, name: str) -> list[Metric]:
    return [
        metric
        for metric in report.audit.metrics
        if metric.name == name
        and metric.condition.casefold() == condition.casefold()
        and metric_is_verified(metric, report.source.text)
    ]


def _recomputed_row(condition: str, name: str, result: Proportion, metric: Metric | None) -> dict[str, str]:
    low, high = result.wilson_percent
    if metric is None:
        check = "No reported value to compare"
    else:
        check = AGREES if agrees(metric.estimate, result) else DIFFERS
    return {
        "Condition": condition,
        "Metric": name,
        "Counts": f"{result.numerator:,}/{result.denominator:,}",
        "Recomputed": f"{result.percent:.2f}%",
        "Wilson 95% CI": f"{low:.2f}% to {high:.2f}%",
        "Reported": metric.estimate if metric else NOT_REPORTED,
        "Check": check,
    }


def _problem_row(condition: str, problem: str) -> dict[str, str]:
    return {
        "Condition": condition,
        "Metric": "",
        "Counts": "",
        "Recomputed": "",
        "Wilson 95% CI": "",
        "Reported": "",
        "Check": problem,
    }


def _missing_row(name: str) -> dict[str, str]:
    return {
        "Metric": name,
        "Condition": "",
        "Estimate": NOT_REPORTED,
        "Confidence interval": "",
        "Source check": "",
        "Source quote": "",
    }


def _markdown_section(report: Report) -> str:
    blocks = [f"# {report.source.title}", *source_lines(report)]
    for section in sections(report):
        blocks.append(f"## {section.heading}")
        if section.bullets:
            blocks.append("\n".join(f"- {bullet}" for bullet in section.bullets))
        if section.rows:
            blocks.append("\n".join(_table(section.rows)))
        if section.note:
            blocks.append(section.note)
    return "\n\n".join(blocks)


def _table(rows: list[dict[str, str]]) -> list[str]:
    header = [_table_line(rows[0].keys()), _table_line("---" for _ in rows[0])]
    return header + [_table_line(row.values()) for row in rows]


def _table_line(cells) -> str:
    cleaned = (" ".join(cell.split()).replace("|", "\\|") for cell in cells)
    return f"| {' | '.join(cleaned)} |"


def _csv_row(report: Report) -> dict[str, str]:
    source, study = report.source, report.audit.study
    rows = metric_rows(report)
    design = design_rows(report)
    endpoints = endpoint_rows(report)
    considerations = consideration_rows(report)
    methods = method_rows(report)
    recomputed = recomputed_rows(report)
    checks = [
        sample_size(report),
        *(row["Source check"] for row in rows + design + endpoints + considerations + methods),
        *(row["Check"] for row in recomputed),
    ]
    return {
        "Title": source.title,
        "Citation": source.citation,
        "URL": source.url,
        "Audited from": source.scope,
        "Model": report.model,
        "Study design": study.design,
        "Sample size": sample_size(report),
        "Population type": study.population_type,
        "Population detail": study.population_detail,
        "Follow-up and attrition": study.follow_up or NOT_REPORTED,
        "Design details": "; ".join(_csv_checked(row, "Topic", "Detail") for row in design),
        "Study endpoints": "; ".join(_csv_checked(row, "Role", "Endpoint") for row in endpoints),
        "Statistical considerations": "; ".join(_csv_checked(row, "Topic", "Detail") for row in considerations),
        "Statistical methods": "; ".join(_csv_checked(row, "What was analysed", "Statistical method") for row in methods)
        or NO_METHODS,
        **{name: _csv_metric(rows, name) for name in METRIC_NAMES},
        "Recomputed from counts": "; ".join(_csv_recomputed(row) for row in recomputed) or NO_COUNTS,
        "Recomputed values that differ": str(sum(row["Check"] == DIFFERS for row in recomputed)),
        "Values to check manually": str(sum(UNVERIFIED in check for check in checks)),
        "Caveats": " | ".join(caveats(report)),
        "Clinical takeaway": " | ".join(takeaways(report)),
    }


def _csv_metric(rows: list[dict[str, str]], name: str) -> str:
    """All values of one metric in a single cell, e.g. 'Trisomy 21: 99.1% (95% CI 97.9-99.7)'."""
    cells = []
    for row in rows:
        if row["Metric"] != name:
            continue
        if not row["Condition"]:
            return row["Estimate"]
        cells.append(f"{row['Condition']}: {row['Estimate']} ({_csv_interval(row)})")
    return "; ".join(cells)


def _csv_checked(row: dict[str, str], subject: str, finding: str) -> str:
    flag = f" ({UNVERIFIED})" if row["Source check"] == UNVERIFIED else ""
    return f"{row[subject]}: {row[finding]}{flag}"


def _csv_recomputed(row: dict[str, str]) -> str:
    if not row["Metric"]:
        return f"{row['Condition']}: {row['Check']}"
    return (
        f"{row['Condition']} {row['Metric']}: {row['Recomputed']} "
        f"(Wilson {row['Wilson 95% CI']}, {row['Counts']}) {row['Check']}"
    )


def _csv_interval(row: dict[str, str]) -> str:
    interval = row["Confidence interval"]
    return "no CI reported" if interval == NOT_REPORTED else interval
