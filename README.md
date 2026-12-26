# PubMed Auditor

Search PubMed, pick papers (or upload a PDF), and get a structured statistical and clinical summary of each one. Providers, models and API keys are all set in one `.env` file.

Each summary covers study design and cohort, sensitivity, specificity, PPV and NPV with confidence intervals, one or two methodological caveats, and a three-bullet clinical takeaway. Export everything to Markdown or CSV.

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

The model must return a verbatim quote for every number. Plain Python code then confirms that the quote is in the paper and contains the number.

- **Number found in source**: the quote and the number are both real.
- **CHECK MANUALLY**: the quote or the number was not found. Do not use it until you have looked.

The check catches invented and altered numbers. It does **not** prove the number was given the right label, such as PPV instead of sensitivity. Read the quote beside each value before you rely on it.

## What the recomputation means

When a paper prints enough 2x2 counts, the app fills in the missing cells, recalculates each metric and adds a Wilson 95% interval. The LLM only copies counts. Code does the arithmetic, and only on counts that passed the source check.

- **Agrees**: the reported value matches at the precision the paper printed.
- **DIFFERS**: the values do not match. This is a prompt to read the paper, not proof of an error. Common innocent reasons are a prevalence-adjusted PPV or NPV, no-calls counted differently, or a count copied from another subgroup.
- **CHECK MANUALLY**: a count was not found in the paper, or the counts do not add up.

Reported and Wilson intervals are not compared automatically, because papers often use another method such as Clopper-Pearson.

## Good to know

- Abstracts often leave out intervals, attrition and PPV. "Not reported" on an abstract means not in the abstract. Upload the PDF for a full audit.
- PubMed's date filter matches the issue date or the online date, so the app shows both.
- Only PubMed records with an abstract are listed.
- Scanned PDFs need OCR first.
- Groq needs a model that supports strict structured outputs. See https://console.groq.com/docs/structured-outputs
- Long PDFs can exceed the per-minute token limit on lower usage tiers.

## Project layout

| File | Job |
| --- | --- |
| `app.py` | Streamlit page |
| `auditor/pubmed.py` | Search and fetch from PubMed |
| `auditor/pdf.py` | PDF text extraction |
| `auditor/prompts.py` | Prompt wording |
| `auditor/schema.py` | Pydantic output schema |
| `.env` | Providers, models, token limits and API keys. Not in Git |
| `.env.example` | Template for `.env` |
| `auditor/config.py` | Reads the LLM settings |
| `auditor/llm.py` | The LLM call |
| `auditor/verify.py` | Source check |
| `auditor/recompute.py` | 2x2 table, metrics and Wilson intervals |
| `auditor/report.py` | Markdown and CSV export |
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

PDF parsing uses PyMuPDF, which is licensed under AGPL-3.0 or a commercial licence from Artifex. Settle this before you put the app in a closed-source product.

This tool supports critical appraisal. It is not medical advice.
