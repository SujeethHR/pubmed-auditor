"""PubMed Auditor: single-page Streamlit interface."""

from dataclasses import dataclass
from functools import partial

import requests
import streamlit as st
from dotenv import load_dotenv
from openai import OpenAIError

from auditor import report as rpt
from auditor.config import load_provider, provider_names
from auditor.export import to_pdf, to_word
from auditor.link import pubmed_term
from auditor.llm import audit
from auditor.pdf import extract_text
from auditor.pmc import fetch_full_text
from auditor.pubmed import Article, find_article, search

PRESET_TERMS = ['"noninvasive prenatal testing"', "single-gene cfDNA", "fetal RHD genotyping"]
DATE_RANGES = {"Last 30 days": 30, "Last 90 days": 90, "Last 180 days": 180, "Last year": 365}
ABSTRACT_ONLY = "abstract only"
WORD_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EXPORTS = (
    ("Word", to_word, "docx", WORD_TYPE),
    ("PDF", to_pdf, "pdf", "application/pdf"),
    ("Markdown", rpt.to_markdown, "md", "text/markdown"),
    ("CSV", rpt.to_csv, "csv", "text/csv"),
)
EXPECTED_ERRORS = (requests.RequestException, OpenAIError, ValueError, RuntimeError)


@dataclass(frozen=True)
class Settings:
    provider_name: str
    terms: list[str]
    days: int
    limit: int


def main() -> None:
    load_dotenv(override=True)
    st.set_page_config(page_title="PubMed Auditor", page_icon="🧬", layout="wide")
    st.session_state.setdefault("result", None)
    st.session_state.setdefault("reports", {})

    settings = render_sidebar()
    st.title("PubMed Auditor")
    st.caption("Find recent papers, extract the statistics, and recompute them from the printed counts.")

    pubmed_tab, link_tab, pdf_tab = st.tabs(["PubMed articles", "Article link", "Upload a PDF"])
    with pubmed_tab:
        render_pubmed(settings)
    with link_tab:
        render_link(settings)
    with pdf_tab:
        render_pdf(settings)
    if st.session_state.reports:
        render_reports(list(st.session_state.reports.values()))


def render_sidebar() -> Settings:
    with st.sidebar:
        st.header("Search")
        terms = st.multiselect(
            "Search terms",
            PRESET_TERMS,
            default=PRESET_TERMS,
            accept_new_options=True,
            help="Type a new term and press Enter. PubMed syntax works. Terms are combined with OR.",
        )
        days = DATE_RANGES[st.selectbox("Publication date", list(DATE_RANGES), index=1)]
        limit = st.slider("Maximum articles", 5, 50, 20, step=5)

        st.header("Model")
        try:
            names = provider_names()
        except ValueError as error:
            st.error(str(error))
            st.stop()
        provider_name = st.selectbox("Provider", names)
    return Settings(provider_name, terms, days, limit)


def render_pubmed(settings: Settings) -> None:
    if st.button("Search PubMed", type="primary"):
        run_search(settings)

    result = st.session_state.result
    if result is None:
        st.info("Set your terms and dates in the sidebar, then search.")
        return
    if not result.articles:
        st.warning("No articles matched. Widen the date range or edit the terms.")
        return

    st.caption(f"Showing the newest {len(result.articles)} of {result.total:,} articles with abstracts.")
    with st.container(height=560):
        selected = [article for article in result.articles if render_article(article)]
    if st.button(f"Audit selected ({len(selected)})", type="primary", disabled=not selected):
        try:
            with st.spinner("Fetching full text"):
                sources = [source_from_article(article) for article in selected]
        except EXPECTED_ERRORS as error:
            st.error(str(error))
            return
        run_audits(sources, settings)


def render_article(article: Article) -> bool:
    """Draw one article and return whether it is ticked."""
    with st.container(border=True):
        ticked = st.checkbox(f"**{escape(article.title)}**", key=f"pick_{article.pmid}")
        if article.retracted:
            st.error("Retracted publication")
        st.caption(
            f"{escape(short_authors(article.authors))}  \n"
            f"{escape(article.journal)} · {article.published} · [PubMed {article.pmid}]({article.url})"
        )
        with st.expander("Abstract"):
            st.write(escape(article.abstract))
    return ticked


def render_link(settings: Settings) -> None:
    st.caption(
        "Paste a PubMed, PubMed Central, DOI or publisher link. "
        "The full text is audited when PubMed Central shares it, otherwise the abstract."
    )
    link = st.text_input("Article link", placeholder="https://doi.org/10.1056/NEJMoa1407349")
    if st.button("Audit link", type="primary"):
        try:
            with st.spinner("Finding the article"):
                source = source_from_article(find_article(pubmed_term(link)))
        except EXPECTED_ERRORS as error:
            st.error(str(error))
            return
        if source.scope == ABSTRACT_ONLY:
            st.warning("Only the abstract is available for this article. Upload the PDF to audit its full methods.")
        run_audits([source], settings)


def render_pdf(settings: Settings) -> None:
    st.caption(
        "The full text is sent to the provider you selected. "
        "Do not upload confidential manuscripts without permission."
    )
    upload = st.file_uploader("PDF manuscript", type="pdf")
    if st.button("Audit PDF", type="primary", disabled=upload is None):
        try:
            text = extract_text(upload.getvalue())
        except EXPECTED_ERRORS as error:
            st.error(str(error))
            return
        run_audits([rpt.Source(upload.name, "", "", "full text PDF", text)], settings)


def run_search(settings: Settings) -> None:
    with st.spinner("Searching PubMed"):
        try:
            st.session_state.result = search(settings.terms, settings.days, settings.limit)
        except EXPECTED_ERRORS as error:
            st.session_state.result = None
            st.error(str(error))


def run_audits(sources: list[rpt.Source], settings: Settings) -> None:
    """Audit in order and stop at the first error. Finished audits are kept."""
    try:
        provider = load_provider(settings.provider_name)
    except ValueError as error:
        st.error(str(error))
        return
    progress = st.progress(0.0)
    for index, source in enumerate(sources):
        progress.progress(index / len(sources), text=f"Auditing {index + 1} of {len(sources)}")
        try:
            result = audit(source.text, source.scope, provider)
        except EXPECTED_ERRORS as error:
            progress.empty()
            st.error(f"Stopped at '{source.title}': {error}")
            return
        st.session_state.reports[source.url or source.title] = rpt.Report(source, provider.model, result)
    progress.empty()


def source_from_article(article: Article) -> rpt.Source:
    """Use the full text when PubMed Central shares it, otherwise the abstract."""
    citation = f"{short_authors(article.authors)}. {article.journal}. {article.published}."
    if article.retracted:
        citation = f"RETRACTED PUBLICATION. {citation}"
    full_text = fetch_full_text(article.pmcid) if article.pmcid else ""
    if not (full_text or article.abstract):
        raise ValueError(f"PubMed has no abstract or full text for '{article.title}'. Upload the PDF.")
    scope = "PubMed Central full text" if full_text else ABSTRACT_ONLY
    text = f"{article.abstract}\n\n{full_text}".strip()
    return rpt.Source(article.title, citation, article.url, scope, text)


def render_reports(reports: list[rpt.Report]) -> None:
    st.divider()
    st.header(f"Audits ({len(reports)})")
    *export_columns, clear = st.columns(len(EXPORTS) + 1)
    for column, (label, export, extension, mime) in zip(export_columns, EXPORTS):
        # Passing a function builds the file only when the button is clicked.
        column.download_button(
            f"Export {label}", partial(export, reports), f"pubmed_audits.{extension}", mime, width="stretch"
        )
    clear.button("Clear audits", on_click=st.session_state.reports.clear, width="stretch")
    for report in reversed(reports):
        render_report(report)


def render_report(report: rpt.Report) -> None:
    with st.container(border=True):
        st.subheader(escape(report.source.title))
        for line in rpt.source_lines(report):
            st.caption(line if line == report.source.url else escape(line))
        for section in rpt.sections(report):
            render_section(section)


def render_section(section: rpt.Section) -> None:
    st.markdown(f"**{section.heading}**")
    if section.bullets:
        st.markdown(bullets(section.bullets))
    if section.rows:
        render_table(section.rows)
    if section.note:
        st.caption(section.note)


def render_table(rows: list[dict[str, str]]) -> None:
    st.table([{key: escape(value) for key, value in row.items()} for row in rows])


def short_authors(authors: str) -> str:
    names = authors.split(", ")
    return authors if len(names) <= 6 else f"{', '.join(names[:6])}, et al"


def bullets(items: list[str]) -> str:
    return "\n".join(f"- {escape(item)}" for item in items)


def escape(text: str) -> str:
    """Stop Streamlit from reading characters in paper text as Markdown or LaTeX."""
    for character in "\\`*_[]$~<":
        text = text.replace(character, f"\\{character}")
    return text.replace(":", "\\:")


main()
