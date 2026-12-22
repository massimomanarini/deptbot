"""Review mode (roadmap step P.12, ADR 0011)."""

from __future__ import annotations

import json
import os
import stat
import time

import pytest
import yaml

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from test_server import HTTP_DIALOGUES, ROOT, Clock, client, offline, say  # noqa: E402
from test_telegram import ask, setup  # noqa: E402

from deptbot import cli, review  # noqa: E402
from deptbot.config import ConfigError  # noqa: E402
from deptbot.review_page import render_page  # noqa: E402
from deptbot.server import create_app  # noqa: E402

T = "siti-veloci"
CONFIG = "configs/siti-veloci.yaml"


def reviewed(path=CONFIG, **settings):
    config = offline(path)
    config.review.enabled = True
    for key, value in settings.items():
        setattr(config.review, key, value)
    return config


def talk(config, *texts, clock=None):
    """One conversation over HTTP: the client, its session id, the replies."""
    clock = clock or Clock()
    c = client(config, clock=clock)
    sid = c.post(f"/v1/{config.tenant}/sessions").json()["session_id"]
    replies = []
    for text in texts:
        clock.now += 10
        replies.append(say(c, config.tenant, sid, text)[0])
    return c, sid, replies


def saved(config) -> str:
    return json.dumps(review.load(config.tenant), ensure_ascii=False)


def test_off_by_default(review_dir):
    config = offline(CONFIG)
    c, _, _ = talk(config, "quanto costa?")
    assert not review_dir.exists()
    assert c.post(f"/v1/{T}/sessions").json()["welcome"] == config.welcome


def test_conversation_is_saved_and_the_visitor_is_told():
    config = reviewed()
    c, sid, replies = talk(config, "quanto costa?", "xyzzy")
    [conversation] = review.load(T)
    assert conversation["channel"] == "web"
    assert [(t["user"], t["reply"]) for t in conversation["turns"]] == [
        ("quanto costa?", replies[0]), ("xyzzy", replies[1])]
    assert [t["outcome"] for t in conversation["turns"]] == ["answered", "not_understood"]
    assert conversation["turns"][0]["department"] == "faq"
    assert sid not in saved(config) and sid != conversation["id"]
    assert config.review.notice in c.post(f"/v1/{T}/sessions").json()["welcome"]


def test_collected_data_is_masked_also_before_it_was_recognized():
    config = reviewed("tests/configs/form.yaml")
    transcript = review.Transcript("web")
    recorder = review.Recorder(config)
    recorder.record(transcript, user="sono Mario", reply="Ciao Mario!", department=None,
                    core_data={}, ms=1)
    assert "Mario" in saved(config)  # nothing says it is a name yet
    recorder.record(transcript, user="ok", reply="ok", department="x",
                    core_data={"form:x": {"said": "ok", "values": {"nome": "Mario"}}}, ms=1)
    assert "Mario" not in saved(config)
    assert "Ciao [nome]!" in saved(config)


@pytest.mark.parametrize("path", HTTP_DIALOGUES, ids=lambda p: p.stem)
def test_no_contact_data_on_disk(path):
    """Every dialogue with a form: no collected value is left in the files."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    config = reviewed(data["config"])
    c, sid, _ = talk(config, *[t["user"] for t in data["turns"]])
    text = saved(config).lower()
    assert "@" not in text.replace("info@example.com", "")
    for name in ("anna", "bruno", "bianchi", "mario", "rossi", "333 123", "3331234567"):
        assert name not in text


@pytest.mark.parametrize("text, expected", [
    ("scrivimi a mario.rossi@example.org.", "scrivimi a [email]."),
    ("chiamami al +39 333 123 4567", "chiamami al [numero]"),
    ("il mio cf è RSSMRA80A01H501U", "il mio cf è [codice fiscale]"),
    ("IT60 X054 2811 1010 0000 0123 456", "[iban]"),
    ("il Silver a 399 € in 48 ore", "il Silver a 399 € in 48 ore"),
])
def test_patterns(text, expected):
    assert review.Masker(offline(CONFIG)).mask(text, {}) == expected


def test_what_belongs_to_the_client_stays_readable():
    masker = review.Masker(offline(CONFIG))
    text = "Scrivici a info@example.com."
    assert masker.mask(text, {}, bot=True) == text
    assert masker.mask(text, {}) == "Scrivici a [email]."
    # core data the model added by itself: a package is not personal, a city may be
    assert masker.values({"pacchetto": "silver", "citta": "Forlì"}) == {"Forlì": "citta"}


def test_files_are_private():
    config = reviewed()
    talk(config, "quanto costa?")
    folder = review.tenant_folder(T)
    [file] = folder.iterdir()
    if os.name == "posix":
        assert stat.S_IMODE(file.stat().st_mode) == 0o600
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_old_conversations_are_deleted_even_when_review_is_off():
    config = reviewed(retention_days=7)
    talk(config, "quanto costa?")
    config.review.enabled = False
    assert review.purge(config, now=time.time() + 6.9 * 86400) == 0
    assert review.purge(config, now=time.time() + 7.1 * 86400) == 1
    assert review.load(T) == []


def test_server_deletes_old_conversations_when_it_starts():
    config = reviewed()
    talk(config, "quanto costa?")
    [file] = review.tenant_folder(T).iterdir()
    os.utime(file, (0, 0))
    with TestClient(create_app([config])):
        for _ in range(100):
            if not file.exists():
                break
            time.sleep(0.02)
    assert not file.exists()


def test_deleting_the_session_deletes_what_was_saved():
    config = reviewed()
    c, sid, _ = talk(config, "quanto costa?")
    c.delete(f"/v1/{T}/sessions/{sid}")
    assert review.load(T) == []


def test_disk_failure_does_not_reach_the_visitor(review_dir, caplog):
    review_dir.write_text("not a folder")
    _, _, [reply] = talk(reviewed(), "quanto costa?")
    assert "299" in reply
    assert "conversation not saved" in caplog.text and "quanto costa" not in caplog.text


def test_broken_turn_is_saved():
    config = reviewed()
    app = create_app([config], clock=Clock())

    def broken(text, session):
        raise RuntimeError
    app.state.tenants[T].orchestrator.handle = broken
    c = TestClient(app, raise_server_exceptions=False)
    sid = c.post(f"/v1/{T}/sessions").json()["session_id"]
    assert c.post(f"/v1/{T}/sessions/{sid}/messages", json={"text": "ciao"}).status_code == 500
    assert review.load(T)[0]["turns"][0]["outcome"] == "error"


def test_never_inside_a_git_project(tmp_path, monkeypatch):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    monkeypatch.setenv(review.FOLDER_ENV, str(tmp_path / "repo" / "chat"))
    with pytest.raises(ConfigError, match="git"):
        create_app([reviewed()])


def test_tenant_name_cannot_leave_the_folder():
    for name in ("..", "a/../../b", "a\\b"):
        assert review.tenant_folder(name).resolve().parent == review.folder().resolve()


def test_telegram_is_saved_and_told_once():
    s = setup(reviewed())
    notice = s.config.review.notice
    assert notice in ask(s, "quanto costa?")  # an old chat: no /start
    assert notice not in ask(s, "e i tempi?")
    assert notice in ask(s, "/start")
    assert notice not in ask(s, "quanto costa?")
    assert [c["channel"] for c in review.load(T)] == ["telegram"] * 2


def test_page_escapes_what_visitors_write():
    config = reviewed()
    talk(config, "<script>alert(1)</script>")
    page = render_page(config, review.load(T))
    assert "<script>alert" not in page and "&lt;script&gt;alert(1)" in page
    assert "Con un problema (1)" in page


def test_review_command(capsys):
    config = reviewed()
    path = str(ROOT / CONFIG)
    talk(config, "quanto costa?")
    talk(config, "in quanto tempo è pronto?")
    assert cli.main(["review", path, "--no-open"]) == 0
    assert "Conversazioni salvate: 2" in capsys.readouterr().out
    page = review.tenant_folder(T) / review.PAGE
    assert "quanto costa?" in page.read_text(encoding="utf-8")
    assert cli.main(["review", path, "--delete", "nope"]) == 1
    one = review.load(T)[0]["id"]
    assert cli.main(["review", path, "--delete", one]) == 0
    assert len(review.load(T)) == 1 and not page.exists()
    assert cli.main(["review", path, "--delete", "tutte"]) == 0
    assert review.load(T) == []


def test_page_does_not_outlive_the_conversations():
    config = reviewed()
    assert cli.main(["review", str(ROOT / CONFIG), "--no-open"]) == 0
    page = review.tenant_folder(T) / review.PAGE
    review.purge(config, now=time.time() + review.PAGE_SECONDS + 60)
    assert not page.exists()


def test_serve_review_turns_it_on(monkeypatch):
    seen = []
    monkeypatch.setattr("deptbot.server.serve", lambda configs, *a, **k: seen.extend(configs))
    assert cli.main(["serve", str(ROOT / CONFIG), "--review"]) == 0
    assert cli.main(["serve", str(ROOT / CONFIG)]) == 0
    assert [c.review.enabled for c in seen] == [True, False]
