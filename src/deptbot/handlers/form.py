"""`form` handler: collect a few fields, ask consent, confirm, send (ADR 0009).

    - id: contatto
      handler: form
      sticky: true
      exit_phrases: ["annulla", "menu"]
      options:
        intro: "Volentieri! Ti faccio qualche domanda veloce."
        extract: llm            # or: simple
        fields:
          - {name: nome,  ask: "Come ti chiami?", type: text}
          - {name: email, ask: "La tua email?",   type: email}
        consent:
          ask: "Acconsenti al trattamento dei dati? (sì/no)"
          refused: "Va bene, non invio nulla."
        confirm: "Riepilogo:\\n{summary}\\nInvio? (sì/no)"
        submit_to: lead_webhook  # a name in the tenant's outputs:
        done: "Grazie {nome}, ti ricontatteremo presto."
        failed: "Non sono riuscito a inviare la richiesta."

How it works:
- `extract: simple` takes the answer as the value of the field just asked.
  `extract: llm` asks the model which fields the user's message contains
  (structured output), so one message can fill several fields and the
  message that opened the form counts too. In both modes the code validates
  every value and picks the next question: the model only proposes values.
- Consent and confirmation are fixed texts answered yes/no, read in code.
  Without a clear "yes" to consent nothing is sent.
- Progress lives in core data under `form:<department id>`, returned through
  HandlerResult.core_data. The form resumes only if the previous bot message
  was its own; otherwise it starts over (so leaving with an exit phrase
  abandons it).
- When the form ends (sent, refused, failed) it returns exit=True and clears
  its progress.
"""

from __future__ import annotations

import logging
import re
from dataclasses import field as dc_field
from dataclasses import fields as dc_fields
from dataclasses import make_dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from deptbot.config import DepartmentConfig, HandlerOptions, TenantConfig
from deptbot.ports import ChatRequest, HandlerResult, Message, OutputContext
from deptbot.registry import build, register
from deptbot.session import Session
from deptbot.text import normalize, render

log = logging.getLogger("deptbot.handlers.form")

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_CHARS = re.compile(r"[\s.\-/()]")
PHONE = re.compile(r"^\+?\d{6,15}$")
MAX_TEXT = 500
DIGIT_RUNS = "01234567890123456789"
# throw-away mailboxes; a tenant can replace the list (`blocked_email_domains`)
DISPOSABLE_DOMAINS = (
    "10minutemail.com", "getnada.com", "guerrillamail.com", "maildrop.cc",
    "mailinator.com", "sharklasers.com", "temp-mail.org", "tempmail.com",
    "trashmail.com", "yopmail.com")

DEFAULT_INVALID = {
    "text": "Non ho capito, puoi ripetere?",
    "email": "Questo indirizzo email non sembra valido.",
    "phone": "Questo numero di telefono non sembra valido.",
    "number": "Mi serve un numero.",
    "choice": "Scegli una delle opzioni indicate.",
}

FieldType = Literal["text", "email", "phone", "number", "choice"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FieldSpec(_Strict):
    name: str = Field(pattern=r"^[a-z_][a-z0-9_]*$")
    ask: str = Field(min_length=1)
    label: str = ""                      # in the summary; default: the name
    type: FieldType = "text"
    required: bool = True
    choices: list[str] = Field(default_factory=list)
    pattern: str | None = None           # extra check, whole value must match
    invalid: str = ""                    # default: by type

    @model_validator(mode="after")
    def _check(self) -> FieldSpec:
        if self.type == "choice" and not self.choices:
            raise ValueError(f"field {self.name!r}: type choice needs choices")
        if self.pattern:
            try:
                re.compile(self.pattern)
            except re.error as e:
                raise ValueError(f"field {self.name!r}: bad pattern ({e})") from None
        return self


class ConsentSpec(_Strict):
    ask: str = Field(min_length=1)
    refused: str = "Va bene, non invio nulla. Se cambi idea sono qui."


def _fake_phone(value: str) -> bool:
    """Obviously invented: one repeated digit (3333333333) or a plain run
    (1234567890). Whether a plausible number exists cannot be known here."""
    digits = re.sub(r"^(\+39|0039)", "", value).lstrip("+")
    return (len(set(digits)) == 1 or digits in DIGIT_RUNS
            or digits in DIGIT_RUNS[::-1])


def validate_value(spec: FieldSpec, raw: Any) -> str | None:
    """The normalized value, or None if it is not valid for the field."""
    if raw is None:
        return None
    value = str(raw).strip()
    if not value or len(value) > MAX_TEXT:
        return None
    if spec.type == "email":
        value = value.lower()
        if not EMAIL.match(value):
            return None
    elif spec.type == "phone":
        value = PHONE_CHARS.sub("", value)
        if not PHONE.match(value) or _fake_phone(value):
            return None
    elif spec.type == "number":
        try:
            float(value.replace(",", "."))
        except ValueError:
            return None
    elif spec.type == "choice":
        by_norm = {normalize(c): c for c in spec.choices}
        if normalize(value) not in by_norm:
            return None
        value = by_norm[normalize(value)]
    if spec.pattern and not re.fullmatch(spec.pattern, value):
        return None
    return value


@register("handler", "form")
class FormHandler:
    class Options(HandlerOptions):
        intro: str = ""
        extract: Literal["simple", "llm"] = "llm"
        fields: list[FieldSpec] = Field(min_length=1)
        consent: ConsentSpec | None = None
        confirm: str = "Ecco il riepilogo:\n{summary}\nConfermi l'invio? (sì/no)"
        confirm_again: str = "Rispondi sì per inviare o no per correggere."
        submit_to: str = Field(min_length=1)
        blocked_email_domains: list[str] = Field(
            default_factory=lambda: list(DISPOSABLE_DOMAINS))
        done: str = "Grazie, richiesta inviata."
        failed: str = "Non sono riuscito a inviare la richiesta, riprova più tardi."
        skip_words: list[str] = Field(default_factory=lambda: ["salta", "no", "nessuno"])
        yes_words: list[str] = Field(default_factory=lambda: [
            "si", "sì", "s", "ok", "certo", "confermo", "va bene", "acconsento",
            "invia", "yes"])
        no_words: list[str] = Field(default_factory=lambda: ["no", "n", "non acconsento"])

        @model_validator(mode="after")
        def _unique_names(self):
            names = [f.name for f in self.fields]
            dup = {n for n in names if names.count(n) > 1}
            if dup:
                raise ValueError(f"duplicate field name(s) {sorted(dup)}")
            return self

    @staticmethod
    def output_refs(options: dict[str, Any]) -> list[str]:
        return [options["submit_to"]]

    def __init__(self, dept: DepartmentConfig, config: TenantConfig):
        from deptbot.outputs import build_output

        self.dept_id = dept.id
        self.tenant = config.tenant
        self.opts = self.Options.model_validate(dept.options)
        self.key = f"form:{dept.id}"
        self.output = build_output(config, self.opts.submit_to)
        self.llm = (build("llm", config.components.get("llm", "default"), config)
                    if self.opts.extract == "llm" else None)
        self._blocked = {d.lower() for d in self.opts.blocked_email_domains}
        self._yes = {normalize(w) for w in self.opts.yes_words}
        self._no = {normalize(w) for w in self.opts.no_words}
        self._skip = {normalize(w) for w in self.opts.skip_words}

    # -- turn --------------------------------------------------------------------

    def answer(self, query: str, session: Session) -> HandlerResult:
        state = session.core_data.get(self.key)
        if not isinstance(state, dict) or _last_bot_message(session) != state.get("said"):
            return self._fields_turn(query, session, {"step": "fields", "values": {}},
                                     first=True)
        if state["step"] == "fields":
            return self._fields_turn(query, session, state, first=False)
        if state["step"] == "consent":
            return self._consent_turn(query, state)
        return self._confirm_turn(query, state)

    def _fields_turn(self, query: str, session: Session, state: dict,
                     first: bool) -> HandlerResult:
        values: dict[str, str] = dict(state["values"])
        asked = None if first else state.get("asking")
        problem = ""

        proposals: dict[str, Any] = {}
        if self.llm is not None:
            proposals = self._extract(session, asked)
        if asked and asked not in proposals:
            spec = self._spec(asked)
            if normalize(query) in self._skip and not spec.required:
                values[asked] = ""
            elif self.llm is None or spec.type != "text":
                # simple mode; or a typed field the model missed: try the answer
                proposals[asked] = query

        for name, raw in proposals.items():
            spec = self._spec(name)
            if spec is None or (name in values and name != asked and values[name]):
                continue
            value = validate_value(spec, raw)
            if value and spec.type == "email" and value.split("@")[1] in self._blocked:
                value = None
            if value is not None:
                values[name] = value
            elif name == asked:
                problem = spec.invalid or DEFAULT_INVALID[spec.type]

        if asked and asked not in values and not problem:
            spec = self._spec(asked)
            problem = spec.invalid or DEFAULT_INVALID[spec.type]
        state = {**state, "values": values}
        missing = next((f for f in self.opts.fields if f.name not in values), None)
        if missing is not None:
            intro = self.opts.intro if first else ""
            return self._say(state | {"step": "fields", "asking": missing.name},
                             intro, problem, missing.ask)
        if self.opts.consent:
            return self._say(state | {"step": "consent", "asking": None},
                             self.opts.intro if first else "", self.opts.consent.ask)
        return self._ask_confirm(state)

    def _consent_turn(self, query: str, state: dict) -> HandlerResult:
        if normalize(query) not in self._yes:
            return self._end(self.opts.consent.refused)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return self._ask_confirm(state | {"consent_at": now})

    def _confirm_turn(self, query: str, state: dict) -> HandlerResult:
        answer = normalize(query)
        if answer in self._yes:
            return self._submit(state)
        if answer in self._no:
            first = self.opts.fields[0]
            return self._say({"step": "fields", "values": {}, "asking": first.name},
                             first.ask)
        return self._say(state, self.opts.confirm_again)

    def _ask_confirm(self, state: dict) -> HandlerResult:
        summary = "\n".join(
            f"- {f.label or f.name}: {state['values'].get(f.name) or '-'}"
            for f in self.opts.fields)
        return self._say(state | {"step": "confirm", "asking": None},
                         render(self.opts.confirm, {**state["values"], "summary": summary}))

    def _submit(self, state: dict) -> HandlerResult:
        values = state["values"]
        record = {
            **values,
            "tenant": self.tenant,
            "department": self.dept_id,
            "submitted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "consent_text": self.opts.consent.ask if self.opts.consent else "",
            "consent_at": state.get("consent_at", ""),
        }
        ctx = OutputContext(tenant=self.tenant, department=self.dept_id,
                            output=self.opts.submit_to)
        result = self.output.send(record, ctx)
        return self._end(render(self.opts.done if result.ok else self.opts.failed, values))

    # -- helpers -----------------------------------------------------------------

    def _spec(self, name: str) -> FieldSpec | None:
        return next((f for f in self.opts.fields if f.name == name), None)

    def _say(self, state: dict, *parts: str) -> HandlerResult:
        reply = "\n".join(p for p in parts if p)
        return HandlerResult(reply=reply, core_data={self.key: {**state, "said": reply}})

    def _end(self, reply: str) -> HandlerResult:
        return HandlerResult(reply=reply, exit=True, core_data={self.key: None})

    def _extract(self, session: Session, asked: str | None) -> dict[str, Any]:
        """Ask the model which field values the user's last message contains."""
        schema = make_dataclass("FormFields", [
            (f.name, str | None, dc_field(default=None)) for f in self.opts.fields])
        schema.__deptbot_form__ = {"fields": {f.name: f.type for f in self.opts.fields},
                                   "asking": asked}
        described = "\n".join(
            f"- {f.name} ({f.type}{', one of: ' + ', '.join(f.choices) if f.choices else ''})"
            f": {f.label or f.ask}" for f in self.opts.fields)
        system = (
            "You extract form fields from a chat. Fields:\n" + described + "\n\n"
            "Return the value of each field that the user states in their LAST "
            "message, exactly as written; null for every other field. Do not guess."
            + (f" The assistant has just asked for `{asked}`." if asked else ""))
        history = session.history[-6:]  # the question just asked and the answer
        try:
            out = self.llm.chat(ChatRequest(
                messages=[Message(role="system", content=system), *history],
                schema=schema)).content
        except Exception as e:  # a provider failure must not lose the form
            log.warning("form extraction failed: tenant=%s department=%s error=%s",
                        self.tenant, self.dept_id, type(e).__name__)
            return {}
        if out is None:
            return {}
        if isinstance(out, dict):
            data = out
        else:
            data = {f.name: getattr(out, f.name, None) for f in dc_fields(out)}
        return {k: v for k, v in data.items() if v not in (None, "")}


def _last_bot_message(session: Session) -> str | None:
    return next((m.content for m in reversed(session.history) if m.role == "assistant"),
                None)
