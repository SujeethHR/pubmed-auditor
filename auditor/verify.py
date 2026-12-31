"""Check extracted numbers against the source text. No LLM involved."""

import re
import unicodedata

from auditor.schema import (
    Count,
    DesignDetail,
    Endpoint,
    Metric,
    StatisticalConsideration,
    StatisticalMethod,
    StudyDesign,
)

NUMBER = re.compile(r"\d+(?:\.\d+)?")
WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
COUNT_WORDS = {word: value for value, word in enumerate(WORDS)} | {"no": 0, "none": 0}


def metric_is_verified(metric: Metric, source: str) -> bool:
    """True when the quote is in the source and holds every reported number."""
    reported = f"{metric.estimate} {metric.confidence_interval or ''}"
    numbers = _numbers(reported)
    return bool(numbers) and numbers <= _numbers(metric.source_quote) and _is_quoted(metric.source_quote, source)


def sample_size_is_verified(study: StudyDesign, source: str) -> bool:
    return _count_is_supported(study.sample_size, study.sample_size_quote or "", source)


def count_is_verified(count: Count, source: str) -> bool:
    return _count_is_supported(count.value, count.source_quote, source)


def detail_is_verified(item: DesignDetail | StatisticalConsideration, source: str) -> bool:
    """True when the quote is in the source and holds every number in the detail."""
    return _numbers(item.detail) <= _numbers(item.source_quote) and _is_quoted(item.source_quote, source)


def endpoint_is_verified(endpoint: Endpoint, source: str) -> bool:
    """True when the quote is in the source and holds the authors' label and every number."""
    quote = endpoint.source_quote
    labelled = endpoint.role == "Not labelled" or endpoint.role.lower() in quote.lower()
    numbers = _numbers(f"{endpoint.endpoint} {endpoint.measurement or ''}")
    return labelled and numbers <= _numbers(quote) and _is_quoted(quote, source)


def method_is_verified(method: StatisticalMethod, source: str) -> bool:
    """True when the quote is in the source and names the method."""
    return _is_quoted(method.method, method.source_quote) and _is_quoted(method.source_quote, source)


def _count_is_supported(value: int, quote: str, source: str) -> bool:
    """Counts may be spelled out, e.g. 'two false negatives' or 'no false positives'."""
    spelled = {COUNT_WORDS[word] for word in re.findall(r"[a-z]+", quote.lower()) if word in COUNT_WORDS}
    return value in _numbers(quote) | spelled and _is_quoted(quote, source)


def _is_quoted(quote: str, source: str) -> bool:
    squashed = _squash(quote)
    return bool(squashed) and squashed in _squash(source)


def _normalise(text: str) -> str:
    """Unify unicode forms, decimal points (99·1) and thousands separators (1,234)."""
    text = unicodedata.normalize("NFKC", text).lower().replace("·", ".")
    return re.sub(r"(?<=\d)[, ](?=\d{3}(?!\d))", "", text)


def _numbers(text: str) -> set[float]:
    return {float(number) for number in NUMBER.findall(_normalise(text))}


def _squash(text: str) -> str:
    """Drop whitespace, dashes, quote marks and "^" so line breaks and typography do not matter."""
    return re.sub(r"[\s\u00ad\u2010-\u2015\u2212\u2018-\u201f\u2032'\"^-]+", "", _normalise(text))
