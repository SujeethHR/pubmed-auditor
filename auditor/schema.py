"""Structured output contract. The LLM must return exactly this shape.

Counts such as "3 takeaway bullets" and "1 to 2 caveats" are named fields, not
list lengths, because LLM providers do not all enforce list lengths.
"""

from typing import Literal, get_args

from pydantic import BaseModel, Field

METRIC_NAMES = ("Sensitivity", "Specificity", "PPV", "NPV")
DesignTopic = Literal[
    "Setting and centres",
    "Study period",
    "Eligibility criteria",
    "Randomisation",
    "Blinding",
    "Index test or intervention",
    "Reference standard or comparator",
    "Registration",
]
DESIGN_TOPICS = get_args(DesignTopic)
StatisticalTopic = Literal[
    "Sample size justification",
    "Analysis population",
    "Significance level",
    "Multiple testing",
    "Missing data",
    "Assumption checks",
    "Software",
]
STATISTICAL_TOPICS = get_args(StatisticalTopic)


class StudyDesign(BaseModel):
    design: str = Field(description="Study design in a few words, e.g. 'Prospective multicentre cohort'.")
    sample_size_quote: str | None = Field(description="Verbatim text stating the sample size. Null if not reported.")
    sample_size: int | None = Field(description="Main analysed sample size (N). Null if not reported.")
    population_type: Literal["Selected", "Unselected", "Mixed", "Not reported"] = Field(
        description="Selected: enrolled for raised risk or a known indication. Unselected: general population."
    )
    population_detail: str = Field(description="One sentence on who was enrolled and why this type was assigned.")
    follow_up: str | None = Field(
        description="Follow-up, attrition, no-call or missing-outcome rate as reported. Null if not reported."
    )


class DesignDetail(BaseModel):
    source_quote: str = Field(description="Verbatim text that states this.")
    topic: DesignTopic
    detail: str = Field(description="What the authors report, in one short sentence.")


class Endpoint(BaseModel):
    source_quote: str = Field(description="Verbatim text that states the endpoint and the authors' label for it.")
    role: Literal["Primary", "Secondary", "Exploratory", "Not labelled"] = Field(
        description="The authors' own label. 'Not labelled' when they do not use one of these words."
    )
    endpoint: str = Field(description="The endpoint or outcome measure, e.g. 'Sensitivity for trisomy 21'.")
    measurement: str | None = Field(description="How and when it was measured, as reported. Null if not reported.")


class Metric(BaseModel):
    source_quote: str = Field(description="Verbatim text containing the estimate and its confidence interval.")
    name: Literal["Sensitivity", "Specificity", "PPV", "NPV"]
    condition: str = Field(description="Target condition or subgroup, e.g. 'Trisomy 21' or 'Fetal RhD'.")
    estimate: str = Field(description="Value exactly as reported, e.g. '99.1%'.")
    confidence_interval: str | None = Field(
        description="Interval exactly as reported, e.g. '95% CI 97.9-99.7'. Null if not reported."
    )


class Count(BaseModel):
    source_quote: str = Field(description="Verbatim text stating this count.")
    kind: Literal[
        "TP", "FP", "FN", "TN", "Affected", "Unaffected", "Test positive", "Test negative", "Total"
    ] = Field(
        description="Affected and Unaffected are totals by reference standard. "
        "Test positive and Test negative are totals by index test. "
        "Total is everyone with both an index test result and a reference standard result."
    )
    value: int


class DiagnosticCounts(BaseModel):
    condition: str = Field(description="Same wording as the matching metric's condition.")
    counts: list[Count]


class StatisticalConsideration(BaseModel):
    source_quote: str = Field(description="Verbatim text that states this.")
    topic: StatisticalTopic
    detail: str = Field(description="What the authors planned or did, in one short sentence.")


class StatisticalMethod(BaseModel):
    source_quote: str = Field(description="Verbatim text that names the method.")
    analysed: str = Field(
        description="The outcome, comparison or relationship analysed, e.g. 'Test failure rate by BMI group'."
    )
    method: str = Field(description="Method name copied word for word from source_quote, e.g. 'Fisher's exact test'.")


class Caveat(BaseModel):
    category: Literal["Sample size", "Selection bias", "Verification bias", "Attrition", "Other"]
    explanation: str = Field(description="One specific sentence tied to this study's numbers or design.")


class Takeaway(BaseModel):
    finding: str = Field(description="What the study found, in plain language.")
    practice: str = Field(description="What it means for clinicians or genetic counselors.")
    caution: str = Field(description="What not to conclude from it.")


class PaperAudit(BaseModel):
    study: StudyDesign
    design_details: list[DesignDetail] = Field(
        description="One entry per topic the text reports. Leave out topics it does not report."
    )
    endpoints: list[Endpoint] = Field(description="Every stated endpoint or outcome measure. Empty if none is stated.")
    metrics: list[Metric] = Field(description="Every reported metric. Empty if none are reported.")
    diagnostic_counts: list[DiagnosticCounts] = Field(
        description="One entry per condition or subgroup with printed 2x2 counts. Empty if none are printed."
    )
    statistical_considerations: list[StatisticalConsideration] = Field(
        description="One entry per topic the text reports. Leave out topics it does not report."
    )
    statistical_methods: list[StatisticalMethod] = Field(
        description="One entry per pairing of analysis and method. Empty if no method is named."
    )
    primary_caveat: Caveat
    secondary_caveat: Caveat | None = Field(description="Null if there is no second material caveat.")
    takeaway: Takeaway
