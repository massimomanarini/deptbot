"""Every YAML example in the Italian guide is a valid config (step P.7).

Each ```yaml block of docs/guida/README.md is a piece of a tenant config: it
is merged into the example tenant (departments replaced by id, other
sections replaced whole) and the result must pass the same validation as
`deptbot validate`.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
import yaml

from deptbot.config import validate_tenant

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "guida" / "README.md"
BASE = yaml.safe_load((ROOT / "configs" / "siti-veloci.yaml").read_text(encoding="utf-8"))
BLOCKS = re.findall(r"```yaml\n(.*?)```", GUIDE.read_text(encoding="utf-8"), flags=re.S)


def test_guide_has_examples():
    assert len(BLOCKS) >= 6


@pytest.mark.parametrize("block", BLOCKS, ids=lambda b: b.split("\n", 1)[0][:40])
def test_guide_example_is_valid(block):
    fragment = yaml.safe_load(block)
    assert isinstance(fragment, dict)
    config = copy.deepcopy(BASE)
    for key, value in fragment.items():
        if key == "departments":
            by_id = {d["id"]: d for d in config["departments"]}
            for dept in value:
                by_id[dept["id"]] = dept
            config["departments"] = list(by_id.values())
        else:
            config[key] = value
    validate_tenant(config, source="docs/guida/README.md")
