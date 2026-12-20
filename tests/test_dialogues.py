"""Conversation regression tests (ADR 0007, tier 1).

Every file under tests/dialogues/**/*.yaml is one test case: it names a tenant
config, then lists user turns with the state expected after each one.

    config: configs/demo.yaml
    title: What the dialogue pins down
    xfail: "step 1.2: why it fails today"   # optional, strict
    turns:
      - user: "ordine 12345"
        expect:
          department: assistenza_ordini     # null = in triage
          sticky: true
          core_data: {order_id: "12345"}    # listed keys only; null = unset
          reply_contains: ["12345"]
          reply_not_contains: ["99999"]

Until roadmap step 2.4 the LLM is the keyword mock from deptbot.defaults; the
`llm:` scripts of ADR 0007 do not exist yet.

`xfail` marks a dialogue that reproduces a known bug. It is strict: once the
bug is fixed the dialogue passes, the run fails, and the fixing PR must remove
the marker.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from deptbot import Session, bootstrap, load_tenant

ROOT = Path(__file__).resolve().parent.parent
DIALOGUES_DIR = Path(__file__).resolve().parent / "dialogues"

FILE_KEYS = {"config", "title", "xfail", "turns"}
TURN_KEYS = {"user", "expect"}
EXPECT_KEYS = {"department", "sticky", "core_data", "reply_contains",
               "reply_not_contains"}


def _load(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    _check_keys(path, "file", data, FILE_KEYS)
    if not data.get("config") or not data.get("turns"):
        raise ValueError(f"{path}: a dialogue needs 'config' and 'turns'")
    for i, turn in enumerate(data["turns"], 1):
        _check_keys(path, f"turn {i}", turn, TURN_KEYS)
        if "user" not in turn:
            raise ValueError(f"{path}: turn {i} has no 'user' message")
        _check_keys(path, f"turn {i} expect", turn.get("expect") or {}, EXPECT_KEYS)
    return data


def _check_keys(path: Path, where: str, block: dict, allowed: set[str]) -> None:
    unknown = set(block) - allowed
    if unknown:
        raise ValueError(
            f"{path}: unknown key(s) in {where}: {sorted(unknown)}; "
            f"allowed: {sorted(allowed)}"
        )


def _params():
    for path in sorted(DIALOGUES_DIR.rglob("*.yaml")):
        data = _load(path)
        marks = []
        if data.get("xfail"):
            marks.append(pytest.mark.xfail(reason=data["xfail"], strict=True))
        case_id = path.relative_to(DIALOGUES_DIR).with_suffix("").as_posix()
        yield pytest.param(path, marks=marks, id=case_id)


def _check(expect: dict, reply: str, session: Session) -> list[str]:
    errors = []
    if "department" in expect and session.department != expect["department"]:
        errors.append(f"department: expected {expect['department']!r}, "
                      f"got {session.department!r}")
    if "sticky" in expect and session.sticky != expect["sticky"]:
        errors.append(f"sticky: expected {expect['sticky']!r}, got {session.sticky!r}")
    for key, value in (expect.get("core_data") or {}).items():
        actual = session.core_data.get(key)
        if actual != value:
            errors.append(f"core_data[{key!r}]: expected {value!r}, got {actual!r}")
    for text in expect.get("reply_contains") or []:
        if text not in reply:
            errors.append(f"reply should contain {text!r}")
    for text in expect.get("reply_not_contains") or []:
        if text in reply:
            errors.append(f"reply should not contain {text!r}")
    return errors


@pytest.mark.parametrize("path", list(_params()))
def test_dialogue(path: Path) -> None:
    data = _load(path)
    config = load_tenant(str(ROOT / data["config"]))
    orch = bootstrap(config)
    session = Session(session_id=path.stem, tenant=config.tenant)

    transcript = []
    for i, turn in enumerate(data["turns"], 1):
        reply = orch.handle(turn["user"], session)
        transcript += [f"  user: {turn['user']}", f"  bot:  {reply}"]
        errors = _check(turn.get("expect") or {}, reply, session)
        if errors:
            pytest.fail(
                f"{data.get('title', path.name)}\n"
                f"turn {i} failed:\n" + "\n".join(f"  - {e}" for e in errors)
                + "\ntranscript:\n" + "\n".join(transcript)
                + f"\nstate: department={session.department!r} "
                f"sticky={session.sticky!r} core_data={session.core_data!r}",
                pytrace=False,
            )
