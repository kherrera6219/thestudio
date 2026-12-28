"""The list of what is stored and sent (``data-care.json``) against the code and the texts."""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONSOLE = ROOT / "apps" / "mission-control"
CODE = ROOT / "services" / "orchestrator" / "orchestrator"
CARE = json.loads((CONSOLE / "app" / "lib" / "data-care.json").read_text("utf-8"))
PROVIDERS = {provider["id"]: provider for provider in CARE["providers"]}
# They make test patterns in the studio itself.
NOT_SENT = {"dry-run", "sample"}


def test_every_provider_in_the_code_is_explained() -> None:
    media = set(importlib.import_module("orchestrator.studio.providers").PROVIDER_TERMS)
    text = {p.stem.removesuffix("_api") for p in (CODE / "llm_delegation").glob("*_api.py")}
    assert set(PROVIDERS) == (media | text) - NOT_SENT


def test_every_address_the_studio_calls_belongs_to_one_of_them() -> None:
    """A new provider needs a line, also when it is called from an unusual place."""
    called = {
        host
        for path in (*CODE.rglob("*.py"), ROOT / "shared_runtime" / "settings_catalog.py")
        for host in re.findall(r"https://([\w.-]+\.[a-z]+)", path.read_text("utf-8"))
    }
    api = {host for provider in PROVIDERS.values() for host in provider["hosts"]}
    pages = {urlsplit(provider["terms_url"]).hostname for provider in PROVIDERS.values()}
    assert api <= called, "an address in data-care.json is not in the code any more"
    assert called - pages == api


def test_the_terms_are_the_ones_the_studio_records() -> None:
    terms = importlib.import_module("orchestrator.studio.providers").PROVIDER_TERMS
    for name in set(PROVIDERS) & set(terms):
        assert PROVIDERS[name]["terms_url"] == terms[name]["terms_url"], name


def test_the_privacy_policy_says_the_same() -> None:
    policy = (ROOT / "docs" / "PRIVACY_POLICY.md").read_text("utf-8")
    assert CARE["stop"] in policy
    for item in CARE["here"]:
        assert f"| {item['what']} | {item['where']} | {item['remove']} |" in policy, item["what"]
    for p in PROVIDERS.values():
        terms = f" ([terms]({p['terms_url']}))" if p["terms_url"] else ""
        line = f"| {p['name']} | {p['used_for']} | {p['sent']} | {p['keeps']}{terms} |"
        assert line in policy, p["name"]


@pytest.mark.parametrize("name", ["gemini", "openai", "anthropic"])
def test_the_first_setup_says_what_the_providers_it_asks_for_get(name) -> None:
    page = (CONSOLE / "electron" / "setup-wizard.html").read_text("utf-8")
    assert f'id="{name}"' in page
    provider = PROVIDERS[name]
    assert f"{provider['sent']}. {provider['keeps']}." in page
