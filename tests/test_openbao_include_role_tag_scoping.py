"""The openbao play lists every phase tag its role declares.

The role is included at run time, so the include's own tags decide whether a
--tags run enters the role at all. A phase tag missing there is unreachable from
site.yml, and the run reports success without doing anything.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _declared_tags(node):
    if isinstance(node, dict):
        tags = node.get("tags", [])
        found = {tags} if isinstance(tags, str) else {t for t in tags if isinstance(t, str)}
        return found.union(*(_declared_tags(value) for value in node.values()))
    if isinstance(node, list):
        return set().union(*(_declared_tags(item) for item in node))
    return set()


def test_the_include_lists_every_phase_tag_the_role_declares():
    role_tags = set()
    for path in (ROOT / "roles/openbao/tasks").rglob("*.yml"):
        role_tags |= _declared_tags(yaml.safe_load(path.read_text(encoding="utf-8")))

    play = yaml.safe_load(
        (ROOT / "playbooks/site/04a-openbao.yml").read_text(encoding="utf-8")
    )[0]
    include = next(t for t in play["tasks"] if t["name"] == "Include openbao role")

    assert role_tags, "no phase tag found in the role"
    # `always` on the include would fire the role's prerequisites on every --tags run.
    assert "always" not in include["tags"]
    assert role_tags - {"always"} - set(include["tags"]) == set()
