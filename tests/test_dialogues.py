"""Conversation regression tests (ADR 0007, tier 1).

Every file under tests/dialogues/**/*.yaml is one test case: it names a tenant
config, then lists user turns with the state expected after each one.

    config: configs/demo.yaml
    title: What the dialogue pins down
    xfail: "step 1.2: why it fails today"   # optional, strict
    documents:                              # optional: seed RAG collections
      negozio-demo_docs: ["deptbot è un framework per chatbot."]
    turns:
      - user: "ordine 12345"
        expect:
          department: assistenza_ordini     # null = in triage
          sticky: true
          core_data: {order_id: "12345"}    # listed keys only; null = unset
          reply_contains: ["12345"]
          reply_not_contains: ["99999"]
          sent:                             # records sent to `memory` outputs
            lead: [{email: "a@b.it"}]       # so far; listed keys only; [] = none

Until roadmap step 2.4 the LLM is the keyword mock from deptbot.defaults,
whatever the tenant configures; the `llm:` scripts of ADR 0007 do not exist
yet. Every output of the tenant is replaced by a `memory` output, so dialogues never touch the network; `sent`
checks the records received during the dialogue.

`xfail` marks a dialogue that reproduces a known bug. It is strict: once the
bug is fixed the dialogue passes, the run fails, and the fixing PR must remove
the marker.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from deptbot import Session, bootstrap, load_tenant
from deptbot.defaults import MemoryOutput
from deptbot.ports import Doc

ROOT = Path(__file__).resolve().parent.parent
DIALOGUES_DIR = Path(__file__).resolve().parent / "dialogues"

FILE_KEYS = {"config", "title", "xfail", "documents", "turns"}
TURN_KEYS = {"user", "expect"}
EXPECT_KEYS = {"department", "sticky", "core_data", "reply_contains",
               "reply_not_contains", "sent"}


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
    for output, records in (expect.get("sent") or {}).items():
        actual = MemoryOutput.sent.get((session.tenant, output), [])
        if len(actual) != len(records):
            errors.append(f"sent[{output!r}]: expected {len(records)} record(s), "
                          f"got {len(actual)}: {actual!r}")
            continue
        for i, (want, got) in enumerate(zip(records, actual)):
            for key, value in want.items():
                if got.get(key) != value:
                    errors.append(f"sent[{output!r}][{i}][{key!r}]: expected "
                                  f"{value!r}, got {got.get(key)!r}")
    return errors


def _seed_documents(orch, config, documents: dict) -> None:
    """Put the dialogue's documents in the store of each RAG department."""
    seeded = set()
    for dept in config.departments:
        handler = orch.handler_for(dept)
        collection = getattr(handler, "collection", None)
        if collection in documents:
            handler.store.upsert(collection, [
                Doc(id=f"{collection}-{i}", text=text)
                for i, text in enumerate(documents[collection])
            ])
            seeded.add(collection)
    missing = set(documents) - seeded
    if missing:
        raise ValueError(f"no RAG department uses collection(s) {sorted(missing)}")


@pytest.mark.parametrize("path", list(_params()))
def test_dialogue(path: Path) -> None:
    data = _load(path)
    config = load_tenant(str(ROOT / data["config"]))
    # dialogues never touch the network: keyword mock LLM, memory outputs
    config.components["llm"], config.llm_options = "default", {}
    for output in config.outputs.values():
        if output.type != "memory":
            output.type, output.options = "memory", {}
    orch = bootstrap(config)
    _seed_documents(orch, config, data.get("documents") or {})
    session = Session(session_id=path.stem, tenant=config.tenant)
    MemoryOutput.sent.clear()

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
