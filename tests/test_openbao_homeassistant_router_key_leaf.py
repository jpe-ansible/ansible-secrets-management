"""Home Assistant's router key: its reader, its generator and its reconcile grant name one int-zone leaf."""

from pathlib import Path

import yaml

from _apps_domain_entries import entry_path
from openbao_reconcile_bounds_helpers import (  # noqa: F401 - rendered_defaults is a fixture
    RECONCILE,
    _capabilities,
    _render,
    _stanzas,
    rendered_defaults,
)

ROOT = Path(__file__).resolve().parents[1]
DOMAINS_FILE = ROOT / "playbooks/group_vars/all/openbao_secrets.yml"
APP = "llm-router-homeassistant"
LEAF = "llm-router/homeassistant/ro"


def _reader():
    domains = yaml.safe_load(DOMAINS_FILE.read_text(encoding="utf-8"))["openbao_secrets_domains"]
    apps = next(domain for domain in domains if domain["name"] == "apps")["paths"]
    readers = [entry for entry in apps if isinstance(entry, dict) and entry_path(entry) == LEAF]
    assert len(readers) == 1, readers
    return readers[0]


def test_reader_generator_and_field_name_agree(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    reader = _reader()

    assert values["openbao_generated_app_secret_paths"][APP] == entry_path(reader)
    assert values["openbao_generated_app_secret_zone_mounts"][APP] == "int"
    # The grammar names the field <SERVICE>_<INSTANCE>_<ACCESS>_<KIND>, upper case with '-' as '_'.
    field = "_".join((reader["service"], reader["instance"], reader["access"], "API_KEY"))
    assert values["openbao_generated_app_secrets"][APP] == [field.upper().replace("-", "_")]


def test_reconcile_grant_comes_from_the_role_defaults(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    context = dict(
        values,
        openbao_seeded_generated_app_secrets={APP: values["openbao_generated_app_secrets"][APP]},
    )

    stanzas = dict(_stanzas(_render(RECONCILE, context)))

    assert _capabilities(stanzas[f"int/data/{LEAF}"]) == ["create", "read", "update"]
