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
def _reader(leaf):
    domains = yaml.safe_load(DOMAINS_FILE.read_text(encoding="utf-8"))["openbao_secrets_domains"]
    apps = next(domain for domain in domains if domain["name"] == "apps")["paths"]
    readers = [entry for entry in apps if isinstance(entry, dict) and entry_path(entry) == leaf]
    assert len(readers) == 1, readers
    return readers[0]


def test_reader_generator_and_field_name_agree(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    for instance in ("homeassistant", "youtrack", "twenty", "cribl", "splunk"):
        app = f"llm-router-{instance}"
        leaf = f"llm-router/{instance}/ro"
        reader = _reader(leaf)
        assert values["openbao_generated_app_secret_paths"][app] == entry_path(reader)
        assert values["openbao_generated_app_secret_zone_mounts"][app] == "int"
        field = "_".join((reader["service"], reader["instance"], reader["access"], "API_KEY"))
        assert values["openbao_generated_app_secrets"][app] == [field.upper().replace("-", "_")]
        context = dict(
            values,
            openbao_seeded_generated_app_secrets={app: values["openbao_generated_app_secrets"][app]},
        )
        stanzas = dict(_stanzas(_render(RECONCILE, context)))
        assert _capabilities(stanzas[f"int/data/{leaf}"]) == ["create", "read", "update"]
