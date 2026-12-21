"""Review mode: conversations kept for a while, to see where a bot goes wrong
(ADR 0011, roadmap step P.12).

    review:
      enabled: true
      retention_days: 30

- Off unless the tenant turns it on. One JSON file per conversation, in
  `folder()/TENANT/`: outside the repository, readable by this user only.
- What is written is masked: values collected by the bot (form fields,
  `extract` fields, other core data), email addresses, long numbers, Italian
  tax codes and IBANs. A value is masked in the whole conversation, also in
  the messages that came before the bot recognized it. This is a best effort:
  a name the bot never collected stays readable.
- The file name is random and is not the session id, which would give access
  to a conversation still open.
- `purge` deletes what is older than `retention_days`. `deptbot serve` runs it
  at start and every hour, `deptbot review` each time.
- A failure here never reaches the visitor: the reply goes out, the log has a
  line without the text.

Standard library only.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .config import ConfigError, TenantConfig
from .text import normalize

log = logging.getLogger("deptbot.review")

FOLDER_ENV = "DEPTBOT_REVIEW_DIR"
PAGE = "revisione.html"   # written by `deptbot review`
PAGE_SECONDS = 86400      # the page is a copy: it must not outlive its sources
MAX_TURNS = 200           # per conversation; later ones are not kept
ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{8}")

EMAIL = re.compile(r"[^\s@<>(),;:]+@[^\s@<>(),;:]+")
TAX_CODE = re.compile(r"\b[A-Z]{6}\d{2}[A-Z]\d{2}[A-Z]\d{3}[A-Z]\b", re.I)
IBAN = re.compile(r"\bIT\d{2} ?[A-Z] ?(?:\d ?){10}(?:[A-Z0-9] ?){11}[A-Z0-9]\b", re.I)
NUMBER = re.compile(r"\+?\d(?:[ .\-/()]{0,2}\d){5,}")  # phones, cards, contracts


def folder() -> Path:
    """Where conversations go. Refuses a folder inside a git repository."""
    path = Path(os.environ.get(FOLDER_ENV) or Path.home() / ".deptbot" / "revisione")
    path = path.expanduser().absolute()
    for parent in (path, *path.parents):
        if (parent / ".git").exists():
            raise ConfigError(f"le conversazioni non possono stare in {path}: è dentro un "
                              f"progetto git e finirebbero online. Indica un'altra cartella "
                              f"con la variabile {FOLDER_ENV}")
    return path


def tenant_folder(tenant: str) -> Path:
    return folder() / quote(tenant, safe="").replace(".", "%2E")


# -- masking -------------------------------------------------------------------------

class Masker:
    """What is personal for a tenant; the values found are kept by Transcript."""

    def __init__(self, config: TenantConfig):
        self.declared: set[str] = set()
        for dept in config.departments:
            self.declared.update(dept.extract)
            fields = dept.options.get("fields")
            for f in fields if isinstance(fields, list) else []:
                # a choice is one of the tenant's own words: worth reading
                if isinstance(f, dict) and f.get("type") != "choice" and f.get("name"):
                    self.declared.add(f["name"])
        self.own = list(_strings(config.model_dump()))
        self._own_words = f" {normalize(' '.join(self.own))} "

    def values(self, core_data: dict[str, Any], top: bool = True) -> dict[str, str]:
        """Value -> label. At the top level the model may have added keys nobody
        declared: masked too, unless the tenant's own texts contain the value."""
        found: dict[str, str] = {}
        for key, value in core_data.items():
            if isinstance(value, dict):
                found.update(self.values(value, top=False))
            elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
                text = str(value).strip()
                if len(text) > 1 and (key in self.declared or (
                        top and f" {normalize(text)} " not in self._own_words)):
                    found[text] = key
        return found

    def mask(self, text: str, values: dict[str, str], bot: bool = False) -> str:
        """`bot`: the tenant's own email and phone stay readable in its replies."""
        for value in sorted(values, key=len, reverse=True):
            pattern = r"\s+".join(re.escape(p) for p in value.split())
            text = re.sub(rf"(?<!\w){pattern}(?!\w)", lambda _: f"[{values[value]}]",
                          text, flags=re.I)

        def label(name: str):
            def replace(match: re.Match) -> str:
                found = match.group().rstrip(".!?\"'")
                if bot and any(found in s for s in self.own):
                    return match.group()
                return f"[{name}]" + match.group()[len(found):]
            return replace
        for pattern, name in ((EMAIL, "email"), (TAX_CODE, "codice fiscale"),
                              (IBAN, "iban"), (NUMBER, "numero")):
            text = pattern.sub(label(name), text)
        return text


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


# -- recording -----------------------------------------------------------------------

@dataclass
class Transcript:
    """One conversation. The unmasked text is in memory only, like the session."""
    channel: str
    started: datetime = field(default_factory=lambda: datetime.now().astimezone())
    turns: list[dict] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)
    id: str = ""

    def __post_init__(self):
        self.id = self.id or f"{self.started:%Y%m%d-%H%M%S}-{secrets.token_hex(4)}"


class Recorder:
    def __init__(self, config: TenantConfig):
        self.config = config
        self.masker = Masker(config)
        self.path = tenant_folder(config.tenant)

    def record(self, transcript: Transcript, *, user: str | None, reply: str,
               department: str | None, core_data: dict, ms: int, failed: bool = False) -> None:
        """Add a turn (`user=None`: the menu button) and rewrite the file."""
        if len(transcript.turns) >= MAX_TURNS:
            return
        transcript.turns.append({
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "user": user, "reply": reply, "department": department,
            "outcome": "error" if failed else self._outcome(user, reply), "ms": ms})
        try:
            transcript.values.update(self.masker.values(core_data))
            self._write(transcript)
        except Exception as e:  # reviewing must never cost the visitor a reply
            log.error("conversation not saved: tenant=%s error=%s", self.config.tenant,
                      type(e).__name__)

    def _outcome(self, user: str | None, reply: str) -> str:
        if user is None:
            return "menu"
        return {self.config.low_confidence_reply: "not_understood",
                self.config.out_of_scope_reply: "out_of_scope",
                self.config.error_reply: "error",
                self.config.limit_reply: "limit"}.get(reply, "answered")

    def _write(self, transcript: Transcript) -> None:
        def masked(text: str | None, bot: bool = False) -> str | None:
            return text and self.masker.mask(text, transcript.values, bot)
        data = {"id": transcript.id, "tenant": self.config.tenant,
                "channel": transcript.channel,
                "started": transcript.started.isoformat(timespec="seconds"),
                "turns": [{**t, "user": masked(t["user"]), "reply": masked(t["reply"], True)}
                          for t in transcript.turns]}
        write_private(self.path / f"{transcript.id}.json",
                      json.dumps(data, ensure_ascii=False, indent=1))

    def delete(self, transcript: Transcript) -> None:
        transcript.turns.clear()
        (self.path / f"{transcript.id}.json").unlink(missing_ok=True)


def write_private(path: Path, text: str) -> None:
    """Replace the file in one step; folder and file for this user only."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(temporary, path)


# -- reading and deleting ------------------------------------------------------------

def load(tenant: str) -> list[dict]:
    """The saved conversations, newest first; unreadable files are skipped."""
    found = []
    for path in _files(tenant):
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            log.warning("conversation not readable: %s (%s)", path.name, type(e).__name__)
    return sorted(found, key=lambda c: c["id"], reverse=True)


def purge(config: TenantConfig, now: float | None = None) -> int:
    """Delete conversations whose last message is older than the retention.
    Runs for a tenant with review off too: old files must still go."""
    now = time.time() if now is None else now
    path = tenant_folder(config.tenant)
    deleted = 0
    for file in [*_files(config.tenant), *path.glob("*.tmp"), path / PAGE]:
        page = file.name == PAGE
        limit = PAGE_SECONDS if page else config.review.retention_days * 86400
        try:
            if now - file.stat().st_mtime > limit:
                file.unlink()
                deleted += not page
        except FileNotFoundError:
            pass
        except OSError as e:
            log.error("conversation not deleted: %s (%s)", file.name, type(e).__name__)
    if deleted:
        log.info("conversations deleted: tenant=%s count=%d", config.tenant, deleted)
    return deleted


def delete(tenant: str, which: str | None = None) -> int:
    """One conversation by id, or all of them. The page goes too: it has copies."""
    files = [f for f in _files(tenant) if which is None or f.stem == which]
    if files or which is None:
        (tenant_folder(tenant) / PAGE).unlink(missing_ok=True)
    for file in files:
        file.unlink(missing_ok=True)
    return len(files)


def _files(tenant: str) -> list[Path]:
    return [p for p in tenant_folder(tenant).glob("*.json") if ID.fullmatch(p.stem)]
