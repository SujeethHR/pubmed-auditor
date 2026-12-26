"""Auditor: send text to an LLM and get back a validated PaperAudit.

Works with any provider that accepts OpenAI-style Chat Completions requests
with a strict JSON schema. Providers are set up in .env.
"""

from openai import OpenAI

from auditor.config import Provider
from auditor.prompts import build_messages
from auditor.schema import PaperAudit


def audit(text: str, scope: str, provider: Provider) -> PaperAudit:
    client = OpenAI(api_key=provider.api_key, base_url=provider.base_url)
    completion = client.chat.completions.parse(
        model=provider.model,
        messages=build_messages(text, scope),
        response_format=PaperAudit,
        max_completion_tokens=provider.max_output_tokens,
    )
    parsed = completion.choices[0].message.parsed
    if parsed is None:
        raise ValueError(f"{provider.model} declined to audit this text.")
    return parsed
