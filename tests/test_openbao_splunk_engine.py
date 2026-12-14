"""The Splunk secrets engine rides the standard external-plugin lifecycle.

The splunk/vault-plugin-splunk release publishes an unsigned checksum file
only, so its pinned SHA-256 is an integrity control, not signature
verification. The engine is disabled by default, mounts at `splunk`, and is
converged with no connection, role, or credential configured: every Splunk
connection and credential is environment data that stays out of this
repository.
"""

import re
from pathlib import Path

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template


ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles/openbao/defaults/main/02c-splunk-engine.yml"
STAGE = ROOT / "roles/openbao/tasks/main/stage_plugins.yml"
ENGINE = ROOT / "roles/openbao/tasks/init/06b-splunk-engine.yml"
INIT = ROOT / "roles/openbao/tasks/init.yml"


def _defaults():
    return yaml.safe_load(DEFAULTS.read_text(encoding="utf-8"))


def _rendered_defaults():
    """The splunk defaults are self-contained; render their expressions."""
    values = _defaults()
    templar = Templar(loader=DataLoader())
    templar.available_variables = values
    for key, value in values.items():
        if isinstance(value, str):
            values[key] = templar.template(trust_as_template(value))
    return values


def _tasks(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _task(tasks, name):
    matches = [t for t in tasks if t.get("name") == name]
    assert len(matches) == 1, name
    return matches[0]


def _when_text(task_node):
    when = task_node.get("when")
    if isinstance(when, list):
        return "\n".join(str(w) for w in when)
    return str(when)


def test_engine_is_disabled_by_default_and_mounts_at_splunk():
    defaults = _defaults()
    assert defaults["openbao_splunk_engine_enabled"] is False
    assert defaults["openbao_splunk_mount"] == "splunk"
    assert defaults["openbao_splunk_plugin_name"] == "vault-plugin-splunk"


def test_release_pins_match_the_published_assets():
    defaults = _rendered_defaults()
    version = defaults["openbao_splunk_plugin_version"]
    assert version == "0.7.0"
    assert defaults["openbao_splunk_plugin_catalog_version"] == f"v{version}"
    tarball = defaults["openbao_splunk_plugin_tarball"]
    assert tarball == f"vault-plugin-splunk_{version}_linux_amd64.tar.bz2"
    assert defaults["openbao_splunk_plugin_binary"] == "vault-plugin-splunk"
    assert defaults["openbao_splunk_plugin_command"] == f"vault-plugin-splunk-v{version}"
    assert defaults["openbao_splunk_plugin_tarball_url"].strip() == (
        "https://github.com/splunk/vault-plugin-splunk/releases/download/"
        f"v{version}/{tarball}"
    )
    digest = defaults["openbao_splunk_plugin_tarball_sha256"]
    assert re.fullmatch(r"[0-9a-f]{64}", digest)


def test_no_splunk_connection_or_credential_input_is_declared():
    defaults = _defaults()
    # The exact declared set: any Splunk connection, role, or credential input
    # is environment data for the consuming playbook, so it must not appear
    # here. A new variable needs a reviewed edit of this contract, not a
    # silent default.
    assert set(defaults) == {
        "openbao_splunk_engine_enabled",
        "openbao_splunk_mount",
        "openbao_splunk_plugin_name",
        "openbao_splunk_plugin_version",
        "openbao_splunk_plugin_catalog_version",
        "openbao_splunk_plugin_release_base_url",
        "openbao_splunk_plugin_release_tag",
        "openbao_splunk_plugin_tarball",
        "openbao_splunk_plugin_binary",
        "openbao_splunk_plugin_command",
        "openbao_splunk_plugin_tarball_url",
        "openbao_splunk_plugin_tarball_sha256",
    }
    assert "lookup(" not in DEFAULTS.read_text(encoding="utf-8")


def test_no_policy_or_task_configures_the_engine():
    templates = (ROOT / "roles/openbao/templates").rglob("*.j2")
    for path in templates:
        assert "splunk/config" not in path.read_text(encoding="utf-8"), path.name
    engine_text = ENGINE.read_text(encoding="utf-8")
    for endpoint in ("config", "roles/", "rotate-root", "creds"):
        assert f"openbao_splunk_mount }}/{endpoint}" not in engine_text, endpoint


def test_staging_tasks_carry_the_plugin_lifecycle():
    stage = _tasks(STAGE)
    download = _task(stage, "Stage the Splunk plugin archive on controller (hash-pinned)")
    get_url = download["ansible.builtin.get_url"]
    assert get_url["checksum"] == "sha256:{{ openbao_splunk_plugin_tarball_sha256 }}"
    assert get_url["url"] == "{{ openbao_splunk_plugin_tarball_url }}"
    assert download["delegate_to"] == "localhost"
    assert download["check_mode"] is False
    assert "openbao_splunk_engine_enabled | bool" in _when_text(download)

    extract = _task(stage, "Extract the Splunk plugin binary into the plugin directory")
    assert extract["ansible.builtin.unarchive"]["include"] == [
        "{{ openbao_splunk_plugin_binary }}"
    ]
    assert extract["ansible.builtin.unarchive"]["mode"] == "0750"

    protect = _task(stage, "Assert the Splunk plugin binary is protected")
    assert "openbao_splunk_extracted_plugin.stat.exists" in protect["ansible.builtin.assert"]["that"]

    install = _task(stage, "Install the immutable Splunk plugin command")
    assert install["register"] == "openbao_splunk_plugin_install_task"
    assert install["ansible.builtin.copy"]["mode"] == "0750"


def test_engine_tasks_register_enable_tune_and_reload():
    engine = _tasks(ENGINE)
    for name in (
        "Check whether the Splunk plugin version is registered",
        "Register the Splunk plugin version",
        "Enable the Splunk secrets engine",
        "Tune the existing Splunk mount to the declared plugin version",
        "Reload the Splunk plugin across the Raft cluster after an upgrade",
    ):
        task_node = _task(engine, name)
        when_text = _when_text(task_node)
        assert "openbao_bootstrap_token is defined" in when_text, name
        assert "openbao_splunk_engine_enabled | bool" in when_text, name
        assert task_node.get("no_log") is True, name

    check = _task(engine, "Check whether the Splunk plugin version is registered")
    assert "bao plugin info" in check["ansible.builtin.command"]["cmd"]
    assert check["failed_when"] is False

    register = _task(engine, "Register the Splunk plugin version")
    cmd = register["ansible.builtin.command"]["cmd"]
    assert "bao plugin register" in cmd
    assert "-sha256={{ openbao_splunk_plugin_stat.stat.checksum }}" in cmd
    assert "-command={{ openbao_splunk_plugin_command }}" in cmd
    assert "secret {{ openbao_splunk_plugin_name }}" in cmd
    assert "(openbao_splunk_plugin_check.rc | default(1)) != 0" in _when_text(register)

    enable = _task(engine, "Enable the Splunk secrets engine")
    cmd = enable["ansible.builtin.command"]["cmd"]
    assert "bao secrets enable -path={{ openbao_splunk_mount }}" in cmd
    assert "-plugin-version={{ openbao_splunk_plugin_catalog_version }}" in cmd
    assert "(openbao_splunk_mount ~ '/') not in (openbao_mounts_raw.stdout | from_json).keys()" in _when_text(enable)

    tune = _task(engine, "Tune the existing Splunk mount to the declared plugin version")
    assert tune["register"] == "openbao_splunk_plugin_tune"
    assert "bao secrets tune -plugin-version=" in tune["ansible.builtin.command"]["cmd"]
    assert tune["ansible.builtin.command"]["cmd"].strip().endswith("{{ openbao_splunk_mount }}/")

    reload_task = _task(engine, "Reload the Splunk plugin across the Raft cluster after an upgrade")
    assert "bao plugin reload -plugin={{ openbao_splunk_plugin_name }} -scope=global" in (
        reload_task["ansible.builtin.command"]["cmd"]
    )
    when_text = _when_text(reload_task)
    assert "openbao_splunk_plugin_tune is changed" in when_text
    assert "openbao_splunk_plugin_install_task is changed" in when_text


def test_engine_import_is_gated_on_the_flag_and_full_set_mode():
    nodes = _tasks(INIT)
    node = next(n for n in nodes if n.get("ansible.builtin.import_tasks") == "init/06b-splunk-engine.yml")
    assert set(node["tags"]) == {"openbao_engines", "splunk"}
    when_text = _when_text(node)
    assert "openbao_splunk_engine_enabled | bool" in when_text
    assert "openbao_select | default({}) | length == 0" in when_text
    assert "not (openbao_bounded_rbac_mode | default(false) | bool)" in when_text


def test_molecule_exercises_the_staging_path():
    converge = yaml.safe_load(
        (ROOT / "molecule/openbao/converge.yml").read_text(encoding="utf-8")
    )
    assert converge[0]["vars"]["openbao_splunk_engine_enabled"] is True
    verify = (
        ROOT / "molecule/openbao/verify/plugins_and_policies.yml"
    ).read_text(encoding="utf-8")
    assert "openbao_splunk_plugin_command" in verify
