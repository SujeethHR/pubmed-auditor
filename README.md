# PubMed Auditor

Search PubMed and pick papers, paste an article link, or upload a PDF, and get a structured statistical and clinical summary of each one. Providers, models and API keys are all set in one `.env` file.

Each summary covers study design and cohort, study endpoints, statistical considerations, what was analysed with which statistical method, sensitivity, specificity, PPV and NPV with confidence intervals, one or two methodological caveats, and a three-bullet clinical takeaway. Export everything to Word, PDF, Markdown or CSV.

## Run it locally

Needs Python 3.12 or newer. `.python-version` pins 3.12 for uv.

With [uv](https://docs.astral.sh/uv/):

```bash
uv sync
source .venv/bin/activate        # Windows: .venv\Scripts\activate
cp .env.example .env             # Skip if you already have a .env file
```

With pip:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Skip if you already have a .env file
```

Open `.env`, paste in the API key for each provider you want to use, and remove the others from `LLM_PROVIDERS` so they do not appear in the sidebar. Then start the app:

```bash
streamlit run app.py
```

Pick a provider in the sidebar, search, tick papers, and click **Audit selected**. Changes to `.env` apply on your next click.

In the sidebar you can also type your own search terms, which accept PubMed syntax and are combined with OR, and set the date range and the maximum number of articles. Retracted papers are flagged in the results.

## Audit from a link

Open the **Article link** tab, paste a link and click **Audit link**. The app reads the article ID inside the link and looks it up in PubMed. It never opens the publisher's page.

- Works with PubMed, PubMed Central, DOI, ScienceDirect, Cell Press, Lancet, AJOG and Nature links, and any publisher link that contains a DOI.
- If a link has no article ID, as on JAMA Network, paste the paper's DOI link instead.
- The paper must be in PubMed. Most preprints are not.

## What the design and statistics sections show

- **Study design and cohort**: design, sample size, population and follow-up, then eight topics: setting and centres, study period, eligibility criteria, randomisation, blinding, index test or intervention, reference standard or comparator, and registration.
- **Study endpoints**: each endpoint with the authors' own label (primary, secondary or exploratory) and how and when it was measured. Endpoints without one of those labels are marked "Not labelled". If no primary endpoint is stated, the table says so.
- **Statistical considerations**: what the authors report on seven topics: sample size justification, analysis population, significance level, multiple testing, missing data, assumption checks and software.
- **What was analysed, and how**: each outcome or comparison beside the statistical method used on it, such as a test, model or confidence interval method. The prompt tells the model not to guess a test when the paper gives only a P value.

Design and statistical topics the text leaves out are marked "Not reported".

## Export

The buttons above the audits export all of them at once.

- **Word** and **PDF**: each paper starts on a new page, in A4 landscape, laid out like the screen. Table cells marked CHECK MANUALLY or DIFFERS are in red.
- **Markdown**: the same content as plain text.
- **CSV**: one row per paper, for comparing papers in Excel.

## Change or add a provider

Edit `.env` only. To add one called `MYLAB`, put `MYLAB` in `LLM_PROVIDERS` and set:

```
MYLAB_BASE_URL="https://..."
MYLAB_MODEL="..."
MYLAB_MAX_OUTPUT_TOKENS="16000"
MYLAB_API_KEY="..."
```

The provider must accept OpenAI-style Chat Completions requests with a strict JSON schema.

## Deploy to Streamlit Community Cloud

1. Push this folder to a GitHub repository, with `app.py` at the root. `.env` is ignored by Git, so your keys stay out of the repository. If you upload files through the GitHub website instead, leave `.env` out yourself.
2. Go to https://share.streamlit.io and choose **Create app**.
3. Select the repository and set the main file to `app.py`.
4. Open **Advanced settings** and choose Python 3.12, to match `.python-version`. The version cannot be changed after deployment without redeploying.
5. In the same window, paste the full contents of your `.env` into **Secrets**.
6. Click **Deploy**.
7. Set the app to private in its sharing settings. Every audit spends your API credit, so anyone who can open the app can spend it.

## What the source check means

The model must return a verbatim quote for the sample size, each metric, each 2x2 count, and each design detail, endpoint and statistical entry. Plain Python code then confirms that the quote is in the paper and contains the number.

- **Number found in source**: the quote and the number are both real.
- **Quote found in source**: used for design details, endpoints and statistics. The quote is real and contains every number in the detail. For a method it also contains the method name, and for a labelled endpoint the word primary, secondary or exploratory.
- **CHECK MANUALLY**: the quote, number, method name or endpoint label was not found. Do not use it until you have looked.

The design label, population, follow-up and attrition, caveats and clinical takeaway are **not** source-checked. Confirm any number in them against the paper.

For the checked fields, this catches invented and altered numbers. It does **not** prove the number was given the right label, such as PPV instead of sensitivity. Read the quote beside each value before you rely on it.

## What the recomputation means

When a paper prints enough 2x2 counts, the app fills in the missing cells, recalculates each metric and adds a Wilson 95% interval. The LLM only copies counts. Code does the arithmetic, and only on counts that passed the source check.

- **Agrees**: the reported value matches at the precision the paper printed.
- **DIFFERS**: the values do not match. This is a prompt to read the paper, not proof of an error. Common innocent reasons are a prevalence-adjusted PPV or NPV, no-calls counted differently, or a count copied from another subgroup.
- **CHECK MANUALLY**: a count was not found in the paper, or the counts do not add up.

Reported and Wilson intervals are not compared automatically, because papers often use another method such as Clopper-Pearson.

## Good to know

- Searched and linked papers are audited from the full text, with its tables, when PubMed Central shares it. Otherwise the abstract is audited. Each audit says which one was used.
- A full text uses many more tokens than an abstract, so tick only the papers you need.
- Abstracts often leave out intervals, attrition and PPV. "Not reported" on an abstract means not in the abstract. Upload the PDF for a full audit.
- PubMed's date filter matches the issue date or the online date, so the app shows both.
- Only PubMed records with an abstract are listed.
- Design, endpoint and statistical topics marked "Not reported" are missing from the text that was audited. On a full text, that is a reporting gap worth noting, unless the topic does not apply, such as randomisation in a cohort study.
- The text you audit is sent to the provider you selected. Do not upload confidential manuscripts without permission.
- Audits last only for the browser session. Export them before you close or refresh the page.
- If one audit in a batch fails, the batch stops there. Finished audits are kept. If fetching a full text fails, no audit in that batch starts.
- Scanned PDFs need OCR first. Password-protected PDFs must be unlocked.
- Groq needs a model that supports strict structured outputs. See https://console.groq.com/docs/structured-outputs
- Long PDFs can exceed the per-minute token limit on lower usage tiers.

## Project layout

| File | Job |
| --- | --- |
| `app.py` | Streamlit page |
| `auditor/pubmed.py` | Search and fetch from PubMed |
| `auditor/link.py` | Article link to PubMed query |
| `auditor/pmc.py` | Full text from PubMed Central |
| `auditor/pdf.py` | PDF text extraction |
| `auditor/prompts.py` | Prompt wording |
| `auditor/schema.py` | Pydantic output schema |
| `.env` | Providers, models, token limits and API keys. Not in Git |
| `.env.example` | Template for `.env` |
| `auditor/config.py` | Reads the LLM settings |
| `auditor/llm.py` | The LLM call |
| `auditor/verify.py` | Source check |
| `auditor/recompute.py` | 2x2 table, metrics and Wilson intervals |
| `auditor/report.py` | Audit sections, and Markdown and CSV export |
| `auditor/export.py` | Word and PDF export |
| `tests/test_auditor.py` | Offline tests |
| `pyproject.toml` | Project details and dependencies for uv |
| `requirements.txt` | The same dependencies for pip and Streamlit Community Cloud. Change both files together |
| `.streamlit/config.toml` | Theme colours |
| `.python-version` | Python version used by uv |
| `src/` | Leftover uv starter code. The app does not use it |

Change the preset search terms in `PRESET_TERMS` in `app.py`.

## Tests

```bash
pip install pytest               # Not needed with uv: uv sync installs it
python -m pytest
```

The tests run offline and need no API key.

## Licensing

PDF parsing and PDF export use PyMuPDF, which is licensed under AGPL-3.0 or a commercial licence from Artifex. Settle this before you put the app in a closed-source product.

This tool supports critical appraisal. It is not medical advice.
