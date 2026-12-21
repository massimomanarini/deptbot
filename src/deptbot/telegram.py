"""Telegram channel (roadmap step P.11, ADR 0010).

    telegram:
      token_env: TELEGRAM_BOT_TOKEN

People open https://t.me/NAME_OF_THE_BOT and talk to the same tenant as on the
website. The channel runs inside `deptbot serve`.

- Long polling: this program asks Telegram for new messages. No public
  address is needed, so it works from a personal computer too. Only one
  program at a time may do it for a given bot.
- Private chats only; groups and channels are ignored.
- A visitor is a Telegram chat. The tenant's `server:` limits apply, and the
  daily ones are shared with the website. Messages of a chat are answered one
  at a time, in order; the reply delay is waited on the event loop.
- /start opens a new conversation, /menu leaves the department, /privacy
  gives the link, /help repeats the welcome.
- The token comes from the environment and is part of every URL: it must not
  reach a log or an error. Neither must texts, names and chat ids.

Standard library only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import urllib.error
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from deptbot.config import ConfigError
from deptbot.gateway import Entry, Gateway, Tenant

log = logging.getLogger("deptbot.telegram")

TOKEN = re.compile(r"\d+:[A-Za-z0-9_-]+")
POLL_SECONDS = 50
MAX_WAITING = 5       # messages of one chat waiting for their turn
WORKERS = 8           # replies prepared at the same time
SEND_ATTEMPTS = 3
# Telegram accepts 4096 UTF-16 units; an emoji may take 2 for one character
MAX_REPLY_CHARS = 2000


class TelegramError(Exception):
    def __init__(self, code: int, message: str, retry_after: float = 0):
        super().__init__(message)
        self.code = code  # HTTP status; 0 = network error
        self.retry_after = retry_after


class TelegramAPI:
    """One method call = one POST. Errors never contain the URL (the token)."""

    def __init__(self, token: str, base_url: str = "https://api.telegram.org"):
        self._url = f"{base_url}/bot{token}/"

    def call(self, method: str, http_timeout: float = 15, **params: Any) -> Any:
        request = urllib.request.Request(
            self._url + method, data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=http_timeout) as r:
                return json.loads(r.read())["result"]
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read())
                description = str(body.get("description", ""))
                wait = float((body.get("parameters") or {}).get("retry_after", 0))
            except (ValueError, AttributeError, TypeError, OSError):
                description, wait = "", 0
            raise TelegramError(e.code, f"HTTP {e.code} {description}".strip(), wait) from None
        except OSError as e:  # URLError and timeouts included
            reason = getattr(e, "reason", None) or type(e).__name__
            raise TelegramError(0, f"network error: {reason}") from None
        except Exception as e:  # truncated or unexpected answer
            raise TelegramError(0, f"unexpected answer: {type(e).__name__}") from None


def telegram_channels(gateway: Gateway, api, sleep=asyncio.sleep) -> list[TelegramChannel]:
    """One channel per tenant with a `telegram:` section and its token set."""
    channels, owners = [], {}
    for name, tenant in gateway.tenants.items():
        if tenant.config.telegram is None:
            continue
        variable = tenant.config.telegram.token_env
        token = os.environ.get(variable, "").strip()
        if not token:
            _tell(f"Telegram ({name}): spento, manca la variabile {variable}")
            continue
        if not TOKEN.fullmatch(token):
            raise ConfigError(f"{variable} non contiene un token di Telegram valido: "
                              "copialo di nuovo da @BotFather")
        if token in owners:
            raise ConfigError(f"{owners[token]} e {name} usano lo stesso bot Telegram: ogni "
                              "cliente ha bisogno del suo, con un token_env diverso")
        owners[token] = name
        channels.append(TelegramChannel(gateway, tenant, api(token), sleep))
    return channels


class TelegramChannel:
    """`start`, `stop` and `receive` run on the event loop; the long poll has
    its own daemon thread, so stopping the server never waits for it."""

    def __init__(self, gateway: Gateway, tenant: Tenant, api: TelegramAPI,
                 sleep=asyncio.sleep):
        self.gateway, self.tenant, self.api, self.sleep = gateway, tenant, api, sleep
        self.texts = tenant.config.telegram
        self.name = tenant.config.tenant
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(WORKERS, thread_name_prefix="telegram")
        # random session ids: one built from the chat id could be guessed and
        # read through the HTTP API
        self._sessions: dict[int, str] = {}
        self._waiting: dict[int, deque[dict]] = {}  # chat -> messages, while busy
        self._warned: dict[int, float] = {}         # chat -> last "slow down"
        self._told: set[int] = set()  # chats that saw the review notice
        self._tasks: set[asyncio.Task] = set()

    # -- receiving -----------------------------------------------------------------

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        threading.Thread(target=self._poll, name=f"telegram-{self.name}", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        for task in self._tasks:
            task.cancel()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _poll(self) -> None:
        offset, connected, pause = 0, False, 1.0
        while not self._stop.is_set():
            try:
                if not connected:
                    username = self.api.call("getMe")["username"]
                    self._set_commands()
                    connected = True
                    _tell(f"Telegram ({self.name}): il bot è su https://t.me/{username}")
                updates = self.api.call("getUpdates", http_timeout=POLL_SECONDS + 10,
                                        timeout=POLL_SECONDS, offset=offset,
                                        allowed_updates=["message"])
                pause = 1.0
            except TelegramError as e:
                if e.code == 401 or (e.code == 404 and not connected):
                    _tell(f"Telegram ({self.name}): token rifiutato, bot spento. Controlla "
                          f"{self.texts.token_env} con @BotFather")
                    return
                if e.code == 409:
                    _tell(f"Telegram ({self.name}): questo bot è già in uso da un altro "
                          "programma o ha un webhook attivo. Riprovo")
                log.warning("poll failed: tenant=%s error=%s", self.name, e)
                self._stop.wait(max(pause, e.retry_after))
                pause = min(pause * 2, 60)
                continue
            for update in updates:
                offset = max(offset, update["update_id"] + 1)
                try:
                    self._loop.call_soon_threadsafe(self.receive, update)
                except RuntimeError:  # the loop is closed: shutting down
                    return

    def _set_commands(self) -> None:
        commands = [("start", self.texts.start_label), ("menu", self.texts.menu_label)]
        if self._privacy():
            commands.append(("privacy", self.texts.privacy_command_label))
        try:
            self.api.call("setMyCommands", commands=[
                {"command": c, "description": d} for c, d in commands])
        except TelegramError as e:  # the bot works without its command menu
            log.warning("command menu not set: tenant=%s error=%s", self.name, e)

    def receive(self, update: dict) -> None:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private" or (message.get("from") or {}).get("is_bot"):
            return
        chat_id = chat["id"]
        waiting = self._waiting.get(chat_id)
        if (not self.gateway.allow(self.tenant, _client(chat_id))
                or (waiting is not None and len(waiting) >= MAX_WAITING)):
            self._slow_down(chat_id)
        elif waiting is not None:
            waiting.append(message)
        else:
            self._waiting[chat_id] = deque([message])
            self._spawn(self._answer_all(chat_id))

    def _slow_down(self, chat_id: int) -> None:
        """Say it once a minute: answering every message would help a flood."""
        now = self.gateway.clock()
        self._warned = {c: t for c, t in self._warned.items() if now - t < 60}
        if chat_id not in self._warned:
            self._warned[chat_id] = now
            self._spawn(self._send(chat_id, self.texts.slow_down_reply))

    def _spawn(self, work) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- answering -----------------------------------------------------------------

    async def _answer_all(self, chat_id: int) -> None:
        waiting = self._waiting[chat_id]
        try:
            while waiting:
                message = waiting.popleft()
                try:
                    reply = await self._answer(chat_id, message)
                except Exception as e:  # one failure must not silence the chat
                    log.error("turn failed: tenant=%s error=%s", self.name, type(e).__name__)
                    reply = self.tenant.config.error_reply
                await self._send(chat_id, reply)
        finally:
            del self._waiting[chat_id]

    async def _answer(self, chat_id: int, message: dict) -> str:
        text = (message.get("text") or "").strip()
        if not text:
            return self.texts.unsupported_reply
        command = text.split()[0].split("@")[0].lower()
        if command == "/start":  # what follows (t.me/bot?start=...) is not used
            self._forget(chat_id)
        if command in ("/start", "/help"):
            self._told.add(chat_id)
            return self._welcome()
        if command == "/privacy" and self._privacy():
            return self._privacy()
        if len(text) > self.tenant.config.server.max_message_chars:
            return self.texts.too_long_reply
        entry = self._entry(chat_id)
        if entry is None:
            return self.tenant.config.error_reply

        ready_at = self.gateway.clock() + self.tenant.config.server.reply_delay_seconds
        typing = asyncio.ensure_future(self._typing(chat_id))
        try:
            reply = await self._run(self._turn, chat_id, entry,
                                    None if command == "/menu" else text)
            wait = ready_at - self.gateway.clock()
            if wait > 0:
                await self.sleep(wait)
        finally:
            typing.cancel()
        if self.tenant.recorder and chat_id not in self._told:
            self._told.add(chat_id)  # a chat older than review mode: no /start
            return self.tenant.with_notice(reply)
        return reply

    def _turn(self, chat_id: int, entry: Entry, text: str | None) -> str:
        with entry.lock:
            return self.gateway.turn(self.tenant, entry, _client(chat_id), text,
                                     channel="telegram")

    def _entry(self, chat_id: int) -> Entry | None:
        """The chat's session; a new one if it expired. None: too many open."""
        entry = self.gateway.session(self.tenant, self._sessions.get(chat_id, ""))
        if entry is None:
            session = self.gateway.open_session(self.tenant)
            if session is None:
                return None
            # forget the chats whose session is gone
            self._sessions = {c: s for c, s in self._sessions.items()
                              if self.gateway.sessions.has(self.name, s)}
            self._sessions[chat_id] = session.session_id
            entry = self.gateway.session(self.tenant, session.session_id)
        return entry

    def _forget(self, chat_id: int) -> None:
        self.gateway.sessions.delete(self.name, self._sessions.pop(chat_id, ""))

    def _privacy(self) -> str:
        url = self.tenant.config.server.privacy_url
        return f"{self.texts.privacy_label} {url}".strip() if url else ""

    def _welcome(self) -> str:
        notice = " ".join(p for p in (self.texts.notice, self._privacy()) if p)
        welcome = (self.texts.welcome or self.tenant.config.welcome).strip()
        return self.tenant.with_notice(f"{welcome}\n\n{notice}".strip())

    # -- sending -------------------------------------------------------------------

    async def _run(self, function, *args):
        return await asyncio.get_running_loop().run_in_executor(self._pool, function, *args)

    async def _call(self, method: str, **params):
        return await self._run(lambda: self.api.call(method, **params))

    async def _typing(self, chat_id: int) -> None:
        """"typing..." lasts about 5 seconds on Telegram: repeat it."""
        while True:
            try:
                await self._call("sendChatAction", chat_id=chat_id, action="typing")
            except TelegramError:
                return  # only cosmetic
            await asyncio.sleep(4.5)

    async def _send(self, chat_id: int, text: str) -> None:
        for part in split_text(text):
            for attempt in range(1, SEND_ATTEMPTS + 1):
                try:
                    # no parse_mode: the text is shown exactly as written
                    await self._call("sendMessage", chat_id=chat_id, text=part,
                                     link_preview_options={"is_disabled": True})
                    break
                except TelegramError as e:
                    retry = e.code in (0, 429) or e.code >= 500
                    if not retry or attempt == SEND_ATTEMPTS:
                        # 403: the person blocked the bot
                        log.warning("reply not sent: tenant=%s error=%s", self.name, e)
                        return
                    await self.sleep(e.retry_after or attempt)


def split_text(text: str, limit: int = MAX_REPLY_CHARS) -> list[str]:
    """Parts within `limit`, cut at a line end or a space when there is one."""
    parts, text = [], text.strip()
    while len(text) > limit:
        cut = max(text.rfind("\n", 0, limit), 0) or max(text.rfind(" ", 0, limit), 0) or limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    return parts + [text] if text else parts


def _client(chat_id: int) -> str:
    return f"telegram:{chat_id}"


def _tell(text: str) -> None:
    print(text, flush=True)
