import contextlib
import datetime
import hmac
import io
import json
import logging
import mimetypes
import os
import queue
import random
import re
import secrets
import signal
import ssl
import tempfile
import threading
import time
import traceback
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional

import requests

__all__ = [
    "Bot", "Ctx", "SplusError", "ReplyTimeout",
    "Obj", "User", "Chat", "Message", "CallbackQuery", "Update",
    "is_rate_limited", "is_forbidden", "is_not_modified",
    "get_user", "get_user_id", "get_name", "get_first_name", "get_username", "get_chat_id", "get_text",
    "parse_command", "split_text", "parse_callback_data", "callback_data",
    "button", "btn", "url_button", "inline_keyboard", "inline_row", "inline_grid", "add_row",
    "confirm_keyboard", "pagination_row", "reply_keyboard", "text_keyboard",
    "contact_request_keyboard", "location_request_keyboard", "remove_keyboard",
    "escape_markdown_v2", "escape_html",
    "log_updates", "allow_users", "only_private",
    "BASE_URL", "MAX_DOWNLOAD", "MAX_MESSAGE_LENGTH", "WEBHOOK_PORTS",
]

BASE_URL = "https://api.splus.ir"
MAX_DOWNLOAD = 20 * 1024 * 1024
MAX_MESSAGE_LENGTH = 4096
WEBHOOK_PORTS = (443, 80, 88, 8443)

log = logging.getLogger("splus")


class SplusError(Exception):
    def __init__(self, message, error_code=None, response=None, retry_after=None):
        super().__init__(message)
        self.description = message
        self.error_code = error_code
        self.response = response
        self.retry_after = retry_after

    @property
    def code(self):
        return self.error_code

    def __str__(self):
        base = super().__str__()
        return f"[{self.error_code}] {base}" if self.error_code else base


class ReplyTimeout(TimeoutError):
    pass


def is_rate_limited(err) -> bool:
    return isinstance(err, SplusError) and err.error_code == 429


def is_forbidden(err) -> bool:
    return isinstance(err, SplusError) and err.error_code == 403


def is_not_modified(err) -> bool:
    return (isinstance(err, SplusError) and err.error_code == 400
            and "not modified" in str(err.description).lower())


def _backoff(attempt: int) -> float:
    d = min(0.5 * (2 ** min(attempt, 6)), 30.0)
    return d + random.random() * d / 2


# ======================================================================
# مدل‌ها
# ======================================================================
class Obj(dict):
    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self.get(name)


class User(Obj):
    @property
    def id(self):
        return self.get("id")

    @property
    def id_str(self) -> str:
        return "" if self.get("id") is None else str(self.get("id"))

    @property
    def first_name(self) -> str:
        return self.get("first_name") or ""

    @property
    def last_name(self) -> str:
        return self.get("last_name") or ""

    @property
    def username(self) -> str:
        return self.get("username") or ""

    @property
    def language_code(self) -> str:
        return self.get("language_code") or ""

    @property
    def is_bot(self) -> bool:
        return bool(self.get("is_bot"))

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def name(self) -> str:
        return self.full_name or self.username or self.id_str

    @property
    def mention(self) -> str:
        return f"@{self.username}" if self.username else self.name


class Chat(Obj):
    @property
    def id(self):
        return self.get("id")

    @property
    def id_str(self) -> str:
        return "" if self.get("id") is None else str(self.get("id"))

    @property
    def type(self) -> str:
        return self.get("type") or ""

    @property
    def title(self) -> str:
        return self.get("title") or ""

    @property
    def username(self) -> str:
        return self.get("username") or ""

    @property
    def first_name(self) -> str:
        return self.get("first_name") or ""

    @property
    def name(self) -> str:
        return self.title or self.first_name or self.username or self.id_str

    @property
    def is_private(self) -> bool:
        return self.type == "private"

    @property
    def is_group(self) -> bool:
        return self.type in ("group", "supergroup")


_MEDIA_KINDS = ("document", "video", "audio", "voice", "animation", "video_note", "sticker")


def _best_photo(photos):
    best = photos[0]
    for p in photos[1:]:
        ps, bs = p.get("file_size") or 0, best.get("file_size") or 0
        if ps > bs or (ps == bs and (p.get("width") or 0) * (p.get("height") or 0)
                       > (best.get("width") or 0) * (best.get("height") or 0)):
            best = p
    return best


def parse_command(text: str, bot_username: str = ""):
    if not isinstance(text, str) or not text.startswith("/"):
        return None
    fields = text.split()
    if not fields:
        return None
    first = fields[0][1:]
    name, at, target = first.partition("@")
    if not name:
        return None
    if at and bot_username and target.lower() != bot_username.lower():
        return None
    return name.lower(), fields[1:]


class Message(Obj):
    @property
    def message_id(self):
        return self.get("message_id")

    @property
    def text(self) -> str:
        return self.get("text") or ""

    @property
    def caption(self) -> str:
        return self.get("caption") or ""

    @property
    def content(self) -> str:
        return self.text or self.caption

    @property
    def chat(self) -> Chat:
        return Chat(self.get("chat") or {})

    @property
    def sender(self) -> User:
        return User(self.get("from") or {})

    @property
    def user(self) -> User:
        return self.sender

    @property
    def chat_id(self):
        return (self.get("chat") or {}).get("id")

    @property
    def user_id(self):
        return (self.get("from") or {}).get("id")

    @property
    def first_name(self) -> str:
        return self.sender.first_name

    @property
    def last_name(self) -> str:
        return self.sender.last_name

    @property
    def full_name(self) -> str:
        return self.sender.full_name

    @property
    def username(self) -> str:
        return self.sender.username

    @property
    def name(self) -> str:
        return self.sender.name

    @property
    def is_private(self) -> bool:
        return self.chat.is_private

    @property
    def is_group(self) -> bool:
        return self.chat.is_group

    @property
    def date_time(self):
        d = self.get("date")
        return datetime.datetime.fromtimestamp(d) if d else None

    @property
    def reply_to(self):
        r = self.get("reply_to_message")
        return Message(r) if r else None

    @property
    def is_reply(self) -> bool:
        return bool(self.get("reply_to_message"))

    @property
    def is_command(self) -> bool:
        return parse_command(self.text) is not None

    @property
    def command(self) -> str:
        p = parse_command(self.text)
        return p[0] if p else ""

    @property
    def args(self) -> List[str]:
        p = parse_command(self.text)
        return p[1] if p else []

    @property
    def arg_string(self) -> str:
        parts = self.text.strip().split(None, 1)
        return parts[1].strip() if len(parts) == 2 else ""

    def _media(self):
        photos = self.get("photo")
        if photos:
            return "photo", _best_photo(photos)
        for kind in _MEDIA_KINDS:
            if self.get(kind):
                return kind, self.get(kind)
        return "", None

    @property
    def media_type(self) -> str:
        return self._media()[0]

    @property
    def has_media(self) -> bool:
        return bool(self.media_type)

    @property
    def file_id(self) -> str:
        info = self._media()[1]
        return (info or {}).get("file_id", "")


class CallbackQuery(Obj):
    @property
    def id(self):
        return self.get("id")

    @property
    def data(self) -> str:
        return self.get("data") or ""

    @property
    def sender(self) -> User:
        return User(self.get("from") or {})

    @property
    def user(self) -> User:
        return self.sender

    @property
    def user_id(self):
        return (self.get("from") or {}).get("id")

    @property
    def name(self) -> str:
        return self.sender.name

    @property
    def chat_id(self):
        m = self.get("message")
        if m:
            return (m.get("chat") or {}).get("id")
        return self.user_id

    @property
    def prefix(self) -> str:
        return self.data.split(":")[0]

    @property
    def args(self) -> List[str]:
        return self.data.split(":")[1:]


class Update(Obj):
    @property
    def update_id(self):
        return self.get("update_id")


def wrap_update(raw) -> Update:
    if isinstance(raw, Update):
        return raw
    u = Update(raw)
    for key in ("message", "edited_message"):
        if isinstance(u.get(key), dict):
            u[key] = Message(u[key])
    cq = u.get("callback_query")
    if isinstance(cq, dict):
        cq = CallbackQuery(cq)
        if isinstance(cq.get("message"), dict):
            cq["message"] = Message(cq["message"])
        u["callback_query"] = cq
    return u


def _id_str(v) -> str:
    return "" if v is None else str(v)


def _update_chat_key(u) -> str:
    m = u.get("message") or u.get("edited_message")
    if m:
        return _id_str((m.get("chat") or {}).get("id"))
    cq = u.get("callback_query")
    if cq:
        msg = cq.get("message")
        if msg:
            return _id_str((msg.get("chat") or {}).get("id"))
        return _id_str((cq.get("from") or {}).get("id"))
    return _id_str(u.get("update_id"))


# ======================================================================
# توابع ساده برای گرفتن اطلاعات (روی هر نوع آپدیت، پیام، کلیک یا کاربر)
# ======================================================================
def get_user(obj) -> User:
    if not obj:
        return User()
    if obj.get("callback_query"):
        return User(obj["callback_query"].get("from") or {})
    m = obj.get("message") or obj.get("edited_message")
    if m:
        return User(m.get("from") or {})
    if "from" in obj:
        return User(obj.get("from") or {})
    return User(obj)


def get_user_id(obj):
    return get_user(obj).id


def get_name(obj) -> str:
    return get_user(obj).name


def get_first_name(obj) -> str:
    return get_user(obj).first_name


def get_username(obj) -> str:
    return get_user(obj).username


def get_chat_id(obj):
    if not obj:
        return None
    if obj.get("callback_query"):
        return CallbackQuery(obj["callback_query"]).chat_id
    m = obj.get("message") or obj.get("edited_message")
    if m:
        return (m.get("chat") or {}).get("id")
    if "chat" in obj:
        return (obj.get("chat") or {}).get("id")
    if "message" in obj and obj.get("message"):
        return (obj["message"].get("chat") or {}).get("id")
    return None


def get_text(obj) -> str:
    if not obj:
        return ""
    m = obj.get("message") or obj.get("edited_message") if "update_id" in obj else obj
    if not m:
        return ""
    return m.get("text") or m.get("caption") or ""


# ======================================================================
# ابزارهای کمکی: کیبورد و قالب‌بندی
# ======================================================================
def button(text: str, callback_data: str = None, url: str = None) -> dict:
    b = {"text": text}
    if callback_data is not None:
        if len(callback_data.encode("utf-8")) > 64:
            raise ValueError("callback_data بیشتر از ۶۴ بایت است")
        b["callback_data"] = callback_data
    if url is not None:
        b["url"] = url
    return b


btn = button


def url_button(text: str, url: str) -> dict:
    return {"text": text, "url": url}


def inline_keyboard(rows: List[List[dict]]) -> dict:
    return {"inline_keyboard": rows}


def inline_row(*buttons: dict) -> dict:
    return {"inline_keyboard": [list(buttons)]}


def inline_grid(cols: int, *buttons: dict) -> dict:
    size = cols if cols > 0 else 1
    return {"inline_keyboard": [list(buttons[i:i + size]) for i in range(0, len(buttons), size)]}


def add_row(keyboard: dict, *buttons: dict) -> dict:
    return {"inline_keyboard": [*keyboard["inline_keyboard"], list(buttons)]}


def confirm_keyboard(yes_text: str, yes_data: str, no_text: str, no_data: str) -> dict:
    return inline_row(button(yes_text, yes_data), button(no_text, no_data))


def callback_data(prefix: str, *parts) -> str:
    return ":".join([str(prefix), *[str(p) for p in parts]])


def parse_callback_data(data: str):
    prefix, *args = str(data).split(":")
    return prefix, args


def pagination_row(prefix: str, page: int, total_pages: int) -> List[dict]:
    row = []
    if page > 1:
        row.append(button("◀️", callback_data(prefix, page - 1)))
    row.append(button(f"{page}/{total_pages}", callback_data(prefix, "noop")))
    if page < total_pages:
        row.append(button("▶️", callback_data(prefix, page + 1)))
    return row


def reply_keyboard(rows: List[List[Any]], resize: bool = True, one_time: bool = False,
                   placeholder: str = None) -> dict:
    kb = {"keyboard": [[{"text": b} if isinstance(b, str) else b for b in row] for row in rows],
          "resize_keyboard": resize, "one_time_keyboard": one_time}
    if placeholder:
        kb["input_field_placeholder"] = placeholder
    return kb


def text_keyboard(*rows: List[str]) -> dict:
    return reply_keyboard([list(r) for r in rows])


def contact_request_keyboard(label: str) -> dict:
    return reply_keyboard([[{"text": label, "request_contact": True}]], one_time=True)


def location_request_keyboard(label: str) -> dict:
    return reply_keyboard([[{"text": label, "request_location": True}]], one_time=True)


def remove_keyboard() -> dict:
    return {"remove_keyboard": True}


_MD2_SPECIAL = r"_*[]()~`>#+-=|{}.!\\"


def escape_markdown_v2(text: str) -> str:
    return re.sub(f"([{re.escape(_MD2_SPECIAL)}])", r"\\\1", str(text))


def escape_html(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def split_text(text: str, limit: int = MAX_MESSAGE_LENGTH) -> List[str]:
    if len(text) <= limit:
        return [text]
    parts = []
    rest = text
    while rest:
        if len(rest) <= limit:
            parts.append(rest)
            break
        window = rest[:limit]
        cut = limit
        nl, sp = window.rfind("\n"), window.rfind(" ")
        if nl > limit / 2:
            cut = nl + 1
        elif sp > limit / 2:
            cut = sp + 1
        parts.append(rest[:cut])
        rest = rest[cut:]
    return [p for p in parts if p.strip()]


# ======================================================================
# زیرساخت داخلی: محدودکننده نرخ، صف پردازش
# ======================================================================
class _Spacer:
    def __init__(self, interval: float):
        self.interval = interval
        self.next = 0.0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            at = max(self.next, now)
            self.next = at + self.interval
        delay = at - now
        if delay > 0:
            time.sleep(delay)

    def idle(self) -> bool:
        return self.next < time.monotonic() - 60


class _Pool:
    def __init__(self, bot: "Bot"):
        self.bot = bot
        n = bot.workers if bot.workers > 0 else 8
        size = bot.queue_size if bot.queue_size > 0 else 64
        self.closed = threading.Event()
        self.queues = [queue.Queue(maxsize=size) for _ in range(n)]
        self.threads = []
        for i, q in enumerate(self.queues):
            t = threading.Thread(target=self._work, args=(q,), name=f"splus-worker-{i}", daemon=True)
            t.start()
            self.threads.append(t)

    def _work(self, q: "queue.Queue"):
        while True:
            try:
                update = q.get(timeout=0.25)
            except queue.Empty:
                if self.closed.is_set():
                    return
                continue
            try:
                self.bot._process(update)
            except Exception:
                log.error("خطا در پردازش آپدیت:\n%s", traceback.format_exc())
            finally:
                q.task_done()

    def submit(self, raw) -> bool:
        update = wrap_update(raw)
        if self.bot._try_waiter(update):
            return True
        idx = zlib.crc32(_update_chat_key(update).encode()) % len(self.queues)
        q = self.queues[idx]
        while not self.closed.is_set():
            try:
                q.put(update, timeout=0.25)
                return True
            except queue.Full:
                continue
        return False

    def stop(self, timeout: float):
        # Workerها صف موجود را تخلیه می‌کنند و سپس با دیدن closed خارج می‌شوند.
        self.closed.set()
        deadline = time.monotonic() + max(0.0, timeout)
        for t in self.threads:
            t.join(max(0.0, deadline - time.monotonic()))


class _Waiter:
    def __init__(self):
        self.event = threading.Event()
        self.message = None


class Ctx:
    def __init__(self, bot: "Bot", update: Update):
        self.bot = bot
        self.update = update
        self.message: Optional[Message] = None
        self.callback: Optional[CallbackQuery] = None
        self.edited = False
        self._store: Dict[str, Any] = {}

    @property
    def user(self) -> User:
        if self.callback:
            return self.callback.sender
        return self.message.sender if self.message else User()

    @property
    def chat(self) -> Chat:
        return self.message.chat if self.message else Chat()

    @property
    def chat_id(self):
        if self.message:
            return self.message.chat_id
        return self.callback.user_id if self.callback else None

    @property
    def user_id(self):
        return self.user.id

    @property
    def name(self) -> str:
        return self.user.name

    @property
    def first_name(self) -> str:
        return self.user.first_name

    @property
    def last_name(self) -> str:
        return self.user.last_name

    @property
    def full_name(self) -> str:
        return self.user.full_name

    @property
    def username(self) -> str:
        return self.user.username

    @property
    def is_private(self) -> bool:
        return bool(self.message and self.message.is_private)

    @property
    def is_group(self) -> bool:
        return bool(self.message and self.message.is_group)

    @property
    def text(self) -> str:
        return self.message.content if self.message else ""

    @property
    def data(self) -> str:
        return self.callback.data if self.callback else ""

    @property
    def command(self) -> str:
        p = parse_command(self.text, self.bot.username)
        return p[0] if p else ""

    @property
    def args(self) -> List[str]:
        p = parse_command(self.text, self.bot.username)
        return p[1] if p else []

    @property
    def arg_string(self) -> str:
        parts = self.text.strip().split(None, 1)
        return parts[1].strip() if len(parts) == 2 else ""

    def set(self, key: str, value):
        self._store[key] = value

    def get(self, key: str, default=None):
        return self._store.get(key, default)

    def send(self, text: str, **kw):
        return self.bot.send_text(self.chat_id, text, **kw)

    def reply(self, text: str, **kw):
        if not self.message:
            raise SplusError("در این آپدیت پیامی وجود ندارد")
        return self.bot.reply(self.message, text, **kw)

    def reply_html(self, text: str, **kw):
        return self.reply(text, parse_mode="HTML", **kw)

    def send_file(self, file, caption: str = None, **kw):
        return self.bot.send_file(self.chat_id, file, caption, **kw)

    def send_photo(self, photo, caption: str = None, **kw):
        return self.bot.send_photo(self.chat_id, photo, caption, **kw)

    def send_document(self, document, caption: str = None, **kw):
        return self.bot.send_document(self.chat_id, document, caption, **kw)

    def edit(self, text: str, **kw):
        if not self.message:
            raise SplusError("در این آپدیت پیامی وجود ندارد")
        return self.bot.edit_text(self.message.chat_id, self.message.message_id, text, **kw)

    def edit_keyboard(self, markup=None):
        if not self.message:
            raise SplusError("در این آپدیت پیامی وجود ندارد")
        return self.bot.edit_keyboard(self.message.chat_id, self.message.message_id, markup)

    def delete(self):
        if not self.message:
            raise SplusError("در این آپدیت پیامی وجود ندارد")
        return self.bot.delete_message(self.message.chat_id, self.message.message_id)

    def answer(self, text: str = None, alert: bool = False):
        if not self.callback:
            raise SplusError("این آپدیت کلیک دکمه نیست")
        return self.bot.answer_callback(self.callback.id, text, alert)

    def typing(self):
        try:
            self.bot.typing(self.chat_id)
        except SplusError:
            pass

    def ask(self, prompt: str, timeout: float = None) -> str:
        self.send(prompt)
        return self.bot.wait_for_message(self.chat_id, self.user_id, timeout).content


def log_updates():
    def middleware(next_handler):
        def wrapper(c: Ctx):
            start = time.monotonic()
            error = None
            try:
                return next_handler(c)
            except Exception as e:
                error = e
                raise
            finally:
                log.info("update=%s user=%s took=%dms err=%s", c.update.get("update_id"),
                         c.user_id, (time.monotonic() - start) * 1000, error)
        return wrapper
    return middleware


def allow_users(*ids):
    allowed = {str(i) for i in ids}

    def middleware(next_handler):
        def wrapper(c: Ctx):
            if _id_str(c.user_id) in allowed:
                return next_handler(c)
        return wrapper
    return middleware


def only_private():
    def middleware(next_handler):
        def wrapper(c: Ctx):
            if c.is_private:
                return next_handler(c)
        return wrapper
    return middleware


# ======================================================================
# Bot
# ======================================================================
class Bot:
    def __init__(self, token: str, base_url: str = BASE_URL, timeout: int = 30,
                 retries: int = 2, auto_answer_callback: bool = True, workers: int = 8,
                 queue_size: int = 64, min_chat_interval: float = 0, global_rate: int = 0,
                 shutdown_timeout: float = 10, debug: bool = False):
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = max(0, retries)
        self.auto_answer_callback = auto_answer_callback
        self.workers = workers
        self.queue_size = queue_size
        self.shutdown_timeout = shutdown_timeout
        self.debug = debug
        # Sessionهای requests بین threadها مشترک نیستند؛ هر thread Session خودش را دارد.
        self._session_local = threading.local()
        self._sessions = []
        self._sessions_lock = threading.Lock()
        self.username = ""

        self._me = None
        self._offset = 0
        self._running = False
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._answered = set()
        self._waiters: Dict[str, _Waiter] = {}
        self._min_chat_interval = min_chat_interval
        self._global = _Spacer(1.0 / global_rate) if global_rate > 0 else None
        self._chat_spacers: Dict[str, _Spacer] = {}

        self._message_handlers: List[tuple] = []
        self._command_handlers: Dict[str, Callable] = {}
        self._callback_handlers: List[Callable] = []
        self._update_handlers: List[Callable] = []

        self._middleware: List[Callable] = []
        self._routes: List[dict] = []
        self._error_handler: Optional[Callable] = None

    # ------------------------------------------------------------------
    # هسته
    # ------------------------------------------------------------------
    def _url(self, method: str) -> str:
        return f"{self.base_url}/bot{self.token}/{method}"

    def _redact(self, text) -> str:
        return str(text).replace(self.token, "<token>") if self.token else str(text)

    def _throttle(self, method: str, params: dict):
        if self._global is None and self._min_chat_interval <= 0:
            return
        m = method.lower()
        if m == "sendchataction" or not m.startswith(("send", "edit", "copy", "forward")):
            return
        if self._global is not None:
            self._global.wait()
        if self._min_chat_interval > 0 and params.get("chat_id") is not None:
            key = _id_str(params["chat_id"])
            with self._state_lock:
                if len(self._chat_spacers) > 4096:
                    for k in [k for k, s in self._chat_spacers.items() if s.idle()]:
                        del self._chat_spacers[k]
                spacer = self._chat_spacers.get(key)
                if spacer is None:
                    spacer = self._chat_spacers[key] = _Spacer(self._min_chat_interval)
            spacer.wait()

    def request(self, method: str, params: Optional[dict] = None,
                files: Optional[dict] = None, timeout: Optional[int] = None) -> Any:
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        self._throttle(method, clean)

        for attempt in range(self.retries + 1):
            failure = None
            retry_in = 0.0
            started = time.monotonic()
            try:
                r = self._post(method, clean, files, timeout)
            except (requests.ConnectionError, requests.Timeout) as e:
                failure = SplusError(f"خطای شبکه: {self._redact(e)}")
                # در متدهای تغییردهنده، ممکن است سرور درخواست را اجرا کرده باشد اما
                # پاسخ به ما نرسیده باشد؛ retry می‌تواند پیام/عملیات تکراری بسازد.
                retry_in = _backoff(attempt) if self._is_retry_safe(method) else 61.0
            except requests.RequestException as e:
                raise SplusError(f"خطای درخواست: {self._redact(e)}") from None
            else:
                if self.debug:
                    log.debug("%s -> HTTP %s (%dms)", method, r.status_code,
                              (time.monotonic() - started) * 1000)
                try:
                    payload = r.json(object_hook=Obj)
                except ValueError:
                    payload = None
                if payload is None or not isinstance(payload, dict):
                    failure = SplusError(f"پاسخ نامعتبر (HTTP {r.status_code}): {r.text[:200]}",
                                         r.status_code)
                    if r.status_code >= 500:
                        retry_in = _backoff(attempt) if self._is_retry_safe(method) else 61.0
                    else:
                        raise failure
                elif payload.get("ok"):
                    return self._wrap(method, payload.get("result"))
                else:
                    code = payload.get("error_code", r.status_code)
                    retry_after = (payload.get("parameters") or {}).get("retry_after")
                    failure = SplusError(payload.get("description", "خطای نامشخص"), code,
                                         payload, retry_after)
                    if code == 429 and retry_after:
                        retry_in = retry_after + 0.5
                    elif code >= 500:
                        retry_in = _backoff(attempt) if self._is_retry_safe(method) else 61.0
                    else:
                        raise failure

            if attempt >= self.retries or retry_in > 60:
                raise failure
            log.warning("%s ناموفق بود (%s)؛ تلاش مجدد پس از %.1f ثانیه", method, failure, retry_in)
            time.sleep(retry_in)
        raise failure

    def _get_session(self):
        session = getattr(self._session_local, "session", None)
        if session is None:
            session = requests.Session()
            self._session_local.session = session
            with self._sessions_lock:
                self._sessions.append(session)
        return session

    def close(self):
        """بستن اتصال‌های HTTP ساخته‌شده توسط threadهای مختلف."""
        with self._sessions_lock:
            sessions, self._sessions = self._sessions, []
        for session in sessions:
            try:
                session.close()
            except Exception:
                log.debug("بستن Session ناموفق بود", exc_info=True)

    @staticmethod
    def _is_retry_safe(method: str) -> bool:
        """متدهایی که تکرارشان در صورت قطع ارتباط، اثر جانبی تکراری نمی‌سازد."""
        name = str(method).lower()
        return name in {
            "getme", "getupdates", "getfile", "getchat", "getchatmember",
            "getchatadministrators", "getuserprofilephotos", "getwebhookinfo",
            "getmycommands", "getstickerset", "getchatmemberscount",
        }

    def _post(self, method: str, clean: dict, files: Optional[dict], timeout):
        session = self._get_session()
        request_timeout = timeout or self.timeout
        if files:
            data = {}
            for k, v in clean.items():
                if isinstance(v, bool):
                    v = "true" if v else "false"
                elif isinstance(v, (dict, list)):
                    v = json.dumps(v, ensure_ascii=False)
                data[k] = v
            self._rewind(files)
            return session.post(self._url(method), data=data, files=files,
                                timeout=request_timeout)
        return session.post(self._url(method), json=clean, timeout=request_timeout)

    @staticmethod
    def _wrap(method: str, result):
        if isinstance(result, dict):
            if "message_id" in result and "chat" in result:
                return Message(result)
            if method == "getMe":
                return User(result)
        elif isinstance(result, list):
            if method == "getUpdates":
                return [wrap_update(u) for u in result]
            if method == "sendMediaGroup":
                return [Message(m) if isinstance(m, dict) else m for m in result]
        return result

    @staticmethod
    def _rewind(files):
        for f in files.values():
            obj = f[1] if isinstance(f, tuple) else f
            if hasattr(obj, "seek"):
                try:
                    obj.seek(0)
                except Exception:
                    pass

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        parts = name.split("_")
        method = parts[0] + "".join(p.capitalize() for p in parts[1:])

        def caller(**kwargs):
            files = kwargs.pop("files", None)
            return self.request(method, kwargs, files=files)
        return caller

    # ------------------------------------------------------------------
    # فایل‌ها: file_id | URL | مسیر محلی | bytes | file object
    # ------------------------------------------------------------------
    @staticmethod
    def _is_local(x) -> bool:
        return isinstance(x, str) and not x.startswith(("http://", "https://")) and os.path.isfile(x)

    def _attach(self, value, name: str, files: dict):
        if self._is_local(value):
            files[name] = (os.path.basename(value), open(value, "rb"))
            return f"attach://{name}"
        if isinstance(value, (bytes, bytearray)):
            files[name] = (name, bytes(value))
            return f"attach://{name}"
        if callable(getattr(value, "read", None)):
            files[name] = value
            return f"attach://{name}"
        return value

    @staticmethod
    def _close_files(files: dict):
        for f in files.values():
            obj = f[1] if isinstance(f, tuple) else f
            if hasattr(obj, "close"):
                try:
                    obj.close()
                except Exception:
                    pass

    def _send_media(self, method: str, field: str, chat_id, file, thumb=None, **kw):
        params = {"chat_id": chat_id, **kw}
        files: dict = {}
        if self._is_local(file):
            files[field] = (os.path.basename(file), open(file, "rb"))
        elif isinstance(file, (bytes, bytearray)):
            files[field] = (field, bytes(file))
        elif callable(getattr(file, "read", None)):
            files[field] = file
        else:
            params[field] = file
        if thumb is not None:
            ref = self._attach(thumb, "thumb_file", files)
            params["thumb"] = ref if str(ref).startswith("attach://") else thumb
        try:
            return self.request(method, params, files=files or None, timeout=120)
        finally:
            self._close_files(files)

    # ------------------------------------------------------------------
    # اطلاعات بات / آپدیت‌ها / وب‌هوک
    # ------------------------------------------------------------------
    def get_me(self):
        return self.request("getMe")

    def me(self) -> User:
        if self._me is None:
            self._me = self.get_me()
            self.username = self._me.username
        return self._me

    def log_out(self):
        return self.request("logOut")

    def close(self):
        return self.request("close")

    def get_updates(self, offset=None, limit=100, timeout=30, allowed_updates=None):
        return self.request("getUpdates", {
            "offset": offset, "limit": limit, "timeout": timeout,
            "allowed_updates": allowed_updates}, timeout=timeout + 10)

    def set_webhook(self, url: str, certificate=None, ip_address=None, max_connections=None,
                    allowed_updates=None, drop_pending_updates=None, secret_token=None):
        params = {"url": url, "ip_address": ip_address, "max_connections": max_connections,
                  "allowed_updates": allowed_updates,
                  "drop_pending_updates": drop_pending_updates, "secret_token": secret_token}
        files = None
        if certificate is not None:
            files = {}
            self._attach(certificate, "certificate", files)
            files = {"certificate": files["certificate"]}
        try:
            return self.request("setWebhook", params, files=files)
        finally:
            if files:
                self._close_files(files)

    def delete_webhook(self, drop_pending_updates: bool = False):
        return self.request("deleteWebhook", {"drop_pending_updates": drop_pending_updates})

    def get_webhook_info(self):
        return self.request("getWebhookInfo")

    # ------------------------------------------------------------------
    # ارسال پیام
    # ------------------------------------------------------------------
    def send_message(self, chat_id, text, parse_mode=None, entities=None, reply_markup=None,
                     disable_web_page_preview=None, reply_to_message_id=None,
                     allow_sending_without_reply=None):
        return self.request("sendMessage", {
            "chat_id": chat_id, "text": text, "parse_mode": parse_mode, "entities": entities,
            "reply_markup": reply_markup, "disable_web_page_preview": disable_web_page_preview,
            "reply_to_message_id": reply_to_message_id,
            "allow_sending_without_reply": allow_sending_without_reply})

    def send_text(self, chat_id, text, **kw):
        return self.send_message(chat_id, text, **kw)

    def send_html(self, chat_id, html, **kw):
        return self.send_message(chat_id, html, parse_mode="HTML", **kw)

    def send_markdown(self, chat_id, md, **kw):
        return self.send_message(chat_id, md, parse_mode="MarkdownV2", **kw)

    def send_keyboard(self, chat_id, text, markup, **kw):
        return self.send_message(chat_id, text, reply_markup=markup, **kw)

    def reply(self, message: dict, text: str, **kw):
        kw.setdefault("reply_to_message_id", message.get("message_id"))
        return self.send_message(message["chat"]["id"], text, **kw)

    def send_long(self, chat_id, text: str, **kw) -> list:
        parts = split_text(text, MAX_MESSAGE_LENGTH)
        sent = []
        for i, part in enumerate(parts):
            opts = dict(kw)
            if i > 0:
                opts.pop("reply_to_message_id", None)
            if i < len(parts) - 1:
                opts.pop("reply_markup", None)
            sent.append(self.send_message(chat_id, part, **opts))
        return sent

    def forward_message(self, chat_id, from_chat_id, message_id):
        return self.request("forwardMessage", {
            "chat_id": chat_id, "from_chat_id": from_chat_id, "message_id": message_id})

    def copy_message(self, chat_id, from_chat_id, message_id, caption=None, parse_mode=None,
                     caption_entities=None, reply_markup=None):
        return self.request("copyMessage", {
            "chat_id": chat_id, "from_chat_id": from_chat_id, "message_id": message_id,
            "caption": caption, "parse_mode": parse_mode,
            "caption_entities": caption_entities, "reply_markup": reply_markup})

    def send_photo(self, chat_id, photo, caption=None, **kw):
        return self._send_media("sendPhoto", "photo", chat_id, photo, caption=caption, **kw)

    def send_audio(self, chat_id, audio, caption=None, thumb=None, **kw):
        return self._send_media("sendAudio", "audio", chat_id, audio, thumb, caption=caption, **kw)

    def send_document(self, chat_id, document, caption=None, thumb=None, **kw):
        return self._send_media("sendDocument", "document", chat_id, document, thumb,
                                caption=caption, **kw)

    def send_video(self, chat_id, video, caption=None, thumb=None, **kw):
        return self._send_media("sendVideo", "video", chat_id, video, thumb, caption=caption, **kw)

    def send_animation(self, chat_id, animation, caption=None, thumb=None, **kw):
        return self._send_media("sendAnimation", "animation", chat_id, animation, thumb,
                                caption=caption, **kw)

    def send_voice(self, chat_id, voice, caption=None, **kw):
        return self._send_media("sendVoice", "voice", chat_id, voice, caption=caption, **kw)

    def send_video_note(self, chat_id, video_note, thumb=None, **kw):
        return self._send_media("sendVideoNote", "video_note", chat_id, video_note, thumb, **kw)

    def send_sticker(self, chat_id, sticker, **kw):
        return self._send_media("sendSticker", "sticker", chat_id, sticker, **kw)

    def send_file(self, chat_id, file, caption=None, **kw):
        name = file if isinstance(file, str) else getattr(file, "name", "") or ""
        ext = os.path.splitext(str(name).split("?")[0].split("#")[0])[1].lower()
        if ext in (".jpg", ".jpeg", ".png", ".webp"):
            return self.send_photo(chat_id, file, caption, **kw)
        if ext == ".gif":
            return self.send_animation(chat_id, file, caption, **kw)
        if ext in (".mp4", ".mov", ".mkv", ".webm"):
            return self.send_video(chat_id, file, caption, **kw)
        if ext in (".mp3", ".m4a", ".wav", ".flac"):
            return self.send_audio(chat_id, file, caption, **kw)
        if ext in (".ogg", ".oga", ".opus"):
            return self.send_voice(chat_id, file, caption, **kw)
        return self.send_document(chat_id, file, caption, **kw)

    def send_media_group(self, chat_id, media: List[dict]):
        if not 2 <= len(media) <= 10:
            raise ValueError("sendMediaGroup باید ۲ تا ۱۰ آیتم داشته باشد")
        files: dict = {}
        items = []
        for i, m in enumerate(media):
            m = dict(m)
            m["media"] = self._attach(m["media"], f"file{i}", files)
            if "thumb" in m:
                m["thumb"] = self._attach(m["thumb"], f"thumb{i}", files)
            items.append(m)
        try:
            return self.request("sendMediaGroup", {"chat_id": chat_id, "media": items},
                                files=files or None, timeout=180)
        finally:
            self._close_files(files)

    def send_location(self, chat_id, latitude, longitude, horizontal_accuracy=None,
                      reply_markup=None):
        return self.request("sendLocation", {
            "chat_id": chat_id, "latitude": latitude, "longitude": longitude,
            "horizontal_accuracy": horizontal_accuracy, "reply_markup": reply_markup})

    def send_contact(self, chat_id, phone_number, first_name, last_name=None, vcard=None,
                     reply_markup=None):
        return self.request("sendContact", {
            "chat_id": chat_id, "phone_number": phone_number, "first_name": first_name,
            "last_name": last_name, "vcard": vcard, "reply_markup": reply_markup})

    def send_chat_action(self, chat_id, action="typing"):
        return self.request("sendChatAction", {"chat_id": chat_id, "action": action})

    def typing(self, chat_id):
        return self.send_chat_action(chat_id, "typing")

    @contextlib.contextmanager
    def with_action(self, chat_id, action: str = "typing"):
        stop = threading.Event()

        def loop():
            while not stop.is_set():
                try:
                    self.send_chat_action(chat_id, action)
                except Exception:
                    pass
                stop.wait(4)

        t = threading.Thread(target=loop, daemon=True)
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join(timeout=5)

    def broadcast(self, chat_ids, text: str, **kw) -> list:
        spacer = _Spacer(0.04)
        results = []
        for chat_id in chat_ids:
            spacer.wait()
            try:
                self.send_message(chat_id, text, **kw)
                results.append((chat_id, None))
            except SplusError as e:
                results.append((chat_id, e))
        return results

    # ------------------------------------------------------------------
    # فایل
    # ------------------------------------------------------------------
    def get_file(self, file_id):
        return self.request("getFile", {"file_id": file_id})

    def download_to(self, file_id: str, fileobj) -> int:
        info = self.get_file(file_id)
        if not info.get("file_path"):
            raise SplusError("file_path در پاسخ getFile نیست")
        if (info.get("file_size") or 0) > MAX_DOWNLOAD:
            raise SplusError("حجم فایل بیشتر از ۲۰ مگابایت است و بات نمی‌تواند آن را دانلود کند")
        url = f"{self.base_url}/file/bot{self.token}/{info['file_path']}"
        try:
            with self._get_session().get(url, stream=True, timeout=120) as r:
                if r.status_code != 200:
                    raise SplusError(f"دانلود ناموفق (HTTP {r.status_code})", r.status_code)
                total = 0
                for chunk in r.iter_content(65536):
                    total += len(chunk)
                    if total > MAX_DOWNLOAD:
                        raise SplusError("حجم دانلود بیشتر از ۲۰ مگابایت شد")
                    fileobj.write(chunk)
                return total
        except requests.RequestException as e:
            raise SplusError(f"خطای دانلود: {self._redact(e)}") from None

    def download_file(self, file_id: str, dest: Optional[str] = None):
        if not dest:
            buf = io.BytesIO()
            self.download_to(file_id, buf)
            return buf.getvalue()
        directory = os.path.dirname(os.path.abspath(dest))
        fd, tmp = tempfile.mkstemp(prefix=".download-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as f:
                self.download_to(file_id, f)
            os.replace(tmp, dest)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise
        return dest

    # ------------------------------------------------------------------
    # ویرایش و حذف
    # ------------------------------------------------------------------
    def edit_message_text(self, text, chat_id=None, message_id=None, parse_mode=None,
                          entities=None, reply_markup=None, disable_web_page_preview=None,
                          inline_message_id=None):
        return self.request("editMessageText", {
            "chat_id": chat_id, "message_id": message_id, "inline_message_id": inline_message_id,
            "text": text, "parse_mode": parse_mode, "entities": entities,
            "reply_markup": reply_markup, "disable_web_page_preview": disable_web_page_preview})

    def edit_message_caption(self, chat_id=None, message_id=None, caption=None, parse_mode=None,
                             caption_entities=None, reply_markup=None, inline_message_id=None):
        return self.request("editMessageCaption", {
            "chat_id": chat_id, "message_id": message_id, "inline_message_id": inline_message_id,
            "caption": caption, "parse_mode": parse_mode,
            "caption_entities": caption_entities, "reply_markup": reply_markup})

    def edit_message_media(self, media: dict, chat_id=None, message_id=None, reply_markup=None,
                           inline_message_id=None):
        files: dict = {}
        media = dict(media)
        media["media"] = self._attach(media["media"], "file0", files)
        try:
            return self.request("editMessageMedia", {
                "chat_id": chat_id, "message_id": message_id, "inline_message_id": inline_message_id,
                "media": media, "reply_markup": reply_markup}, files=files or None, timeout=120)
        finally:
            self._close_files(files)

    def edit_message_reply_markup(self, chat_id=None, message_id=None, reply_markup=None,
                                  inline_message_id=None):
        return self.request("editMessageReplyMarkup", {
            "chat_id": chat_id, "message_id": message_id, "inline_message_id": inline_message_id,
            "reply_markup": reply_markup})

    def edit_text(self, chat_id, message_id, text: str, **kw):
        try:
            result = self.edit_message_text(text, chat_id=chat_id, message_id=message_id, **kw)
        except SplusError as e:
            if is_not_modified(e):
                return None
            raise
        return None if result is True else result

    def edit_keyboard(self, chat_id, message_id, markup=None):
        try:
            self.edit_message_reply_markup(chat_id=chat_id, message_id=message_id,
                                           reply_markup=markup if markup is not None
                                           else {"inline_keyboard": []})
        except SplusError as e:
            if not is_not_modified(e):
                raise

    def delete_message(self, chat_id, message_id):
        return self.request("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    def delete_messages(self, chat_id, *message_ids):
        first = None
        for mid in message_ids:
            try:
                self.delete_message(chat_id, mid)
            except SplusError as e:
                first = first or e
        if first:
            raise first

    # ------------------------------------------------------------------
    # callback / دستورات / چت
    # ------------------------------------------------------------------
    def answer_callback_query(self, callback_query_id, text=None, show_alert=None, url=None,
                              cache_time=None):
        with self._state_lock:
            self._answered.add(callback_query_id)
        return self.request("answerCallbackQuery", {
            "callback_query_id": callback_query_id, "text": text, "show_alert": show_alert,
            "url": url, "cache_time": cache_time})

    def answer_callback(self, callback_query_id, text=None, alert=False):
        return self.answer_callback_query(callback_query_id, text=text or None,
                                          show_alert=True if alert else None)

    def set_my_commands(self, commands: List[dict], scope=None, language_code=None):
        return self.request("setMyCommands", {
            "commands": commands, "scope": scope, "language_code": language_code})

    def set_commands(self, *commands):
        items = []
        for c in commands:
            if isinstance(c, dict):
                items.append(c)
            else:
                items.append({"command": str(c[0]).lstrip("/"), "description": c[1]})
        return self.set_my_commands(items)

    def delete_my_commands(self, scope=None, language_code=None):
        return self.request("deleteMyCommands", {"scope": scope, "language_code": language_code})

    def get_my_commands(self, scope=None, language_code=None):
        return self.request("getMyCommands", {"scope": scope, "language_code": language_code})

    def get_chat(self, chat_id):
        return self.request("getChat", {"chat_id": chat_id})

    def pin_chat_message(self, chat_id, message_id):
        return self.request("pinChatMessage", {"chat_id": chat_id, "message_id": message_id})

    def unpin_chat_message(self, chat_id, message_id=None):
        return self.request("unpinChatMessage", {"chat_id": chat_id, "message_id": message_id})

    def get_user_profile_photos(self, user_id, offset=None, limit=None):
        return self.request("getUserProfilePhotos", {
            "user_id": user_id, "offset": offset, "limit": limit})

    def get_sticker_set(self, name):
        return self.request("getStickerSet", {"name": name})

    # ------------------------------------------------------------------
    # هندلرهای ساده
    # ------------------------------------------------------------------
    def on_message(self, func: Callable):
        self._message_handlers.append((True, False, func))
        return func

    def on_edited_message(self, func: Callable):
        self._message_handlers.append((False, True, func))
        return func

    def on_any_message(self, func: Callable):
        self._message_handlers.append((True, True, func))
        return func

    def on_command(self, command: str):
        def deco(func):
            self._command_handlers[command.lstrip("/").lower()] = func
            return func
        return deco

    def on_callback(self, func: Callable):
        self._callback_handlers.append(func)
        return func

    def on_update(self, func: Callable):
        self._update_handlers.append(func)
        return func

    # ------------------------------------------------------------------
    # مسیریاب جدید (Ctx)
    # ------------------------------------------------------------------
    def use(self, *middleware):
        self._middleware.extend(middleware)

    def on_error(self, func: Callable):
        self._error_handler = func
        return func

    def cmd(self, name: str):
        def deco(func):
            self._routes.append({"kind": "command", "name": name.lstrip("/").lower(), "handler": func})
            return func
        return deco

    def text(self, func: Callable):
        self._routes.append({"kind": "text", "handler": func})
        return func

    def hears(self, pattern):
        regex = pattern if hasattr(pattern, "search") else re.compile(pattern)

        def deco(func):
            self._routes.append({"kind": "hears", "re": regex, "handler": func})
            return func
        return deco

    def media(self, func: Callable):
        self._routes.append({"kind": "media", "handler": func})
        return func

    def action(self, prefix: str):
        def deco(func):
            self._routes.append({"kind": "action", "name": prefix, "handler": func})
            return func
        return deco

    def edited(self, func: Callable):
        self._routes.append({"kind": "edited", "handler": func})
        return func

    def _match_message(self, msg: Message):
        parsed = parse_command(msg.text, self.username)
        if parsed:
            for r in self._routes:
                if r["kind"] == "command" and r["name"] == parsed[0]:
                    return r["handler"]
        content = msg.content
        for r in self._routes:
            kind = r["kind"]
            if kind == "hears" and r["re"].search(content):
                return r["handler"]
            if kind == "text" and msg.text:
                return r["handler"]
            if kind == "media" and msg.has_media:
                return r["handler"]
        return None

    def _dispatch(self, update: Update):
        if not self._routes:
            return
        c = Ctx(self, update)
        handler = None

        cq = update.get("callback_query")
        if cq:
            c.callback = cq
            c.message = cq.get("message")
            for r in self._routes:
                if r["kind"] == "action" and cq.data.startswith(r["name"]):
                    handler = r["handler"]
                    break
        elif update.get("edited_message") and not update.get("message"):
            c.message = update["edited_message"]
            c.edited = True
            for r in self._routes:
                if r["kind"] == "edited":
                    handler = r["handler"]
                    break
        elif update.get("message"):
            c.message = update["message"]
            handler = self._match_message(c.message)

        if handler is None:
            return

        for mw in reversed(self._middleware):
            handler = mw(handler)

        try:
            handler(c)
        except Exception as e:
            if self._error_handler:
                try:
                    self._error_handler(c, e)
                except Exception:
                    log.error("خطا در on_error:\n%s", traceback.format_exc())
            else:
                log.error("خطا در هندلر:\n%s", traceback.format_exc())

    # ------------------------------------------------------------------
    # پرسش و پاسخ
    # ------------------------------------------------------------------
    def _wait_key(self, chat_id, user_id) -> str:
        return f"{_id_str(chat_id)}|{_id_str(user_id)}"

    def wait_for_message(self, chat_id, user_id, timeout: float = None) -> Message:
        key = self._wait_key(chat_id, user_id)
        waiter = _Waiter()
        with self._state_lock:
            if key in self._waiters:
                raise SplusError("هم‌اکنون منتظر پیام همین کاربر هستم")
            self._waiters[key] = waiter
        try:
            if not waiter.event.wait(timeout):
                raise ReplyTimeout("مهلت دریافت پاسخ تمام شد")
            return waiter.message
        finally:
            with self._state_lock:
                if self._waiters.get(key) is waiter:
                    del self._waiters[key]

    def ask(self, chat_id, user_id, prompt: str, timeout: float = None) -> str:
        self.send_message(chat_id, prompt)
        return self.wait_for_message(chat_id, user_id, timeout).content

    def _try_waiter(self, update: Update) -> bool:
        m = update.get("message")
        if not m or m.text.startswith("/"):
            return False
        key = self._wait_key(m.chat_id, m.user_id)
        with self._state_lock:
            waiter = self._waiters.pop(key, None)
        if waiter is None:
            return False
        waiter.message = m
        waiter.event.set()
        return True

    # ------------------------------------------------------------------
    # پردازش آپدیت
    # ------------------------------------------------------------------
    def process_update(self, update: dict):
        update = wrap_update(update)
        if self._try_waiter(update):
            return
        self._process(update)

    def _process(self, update: Update):
        for h in self._update_handlers:
            self._safe_call(h, update)

        is_edited = not update.get("message") and bool(update.get("edited_message"))
        msg = update.get("message") or update.get("edited_message")

        if msg:
            handled = False
            if not is_edited:
                parsed = parse_command(msg.text, self.username)
                handler = self._command_handlers.get(parsed[0]) if parsed else None
                if handler:
                    self._safe_call(handler, msg)
                    handled = True
            if not handled:
                for want_new, want_edited, h in self._message_handlers:
                    if (want_edited if is_edited else want_new):
                        self._safe_call(h, msg)

        cq = update.get("callback_query")
        if cq:
            for h in self._callback_handlers:
                self._safe_call(h, cq)

        self._dispatch(update)

        if cq:
            with self._state_lock:
                answered = cq.id in self._answered
            if self.auto_answer_callback and not answered:
                try:
                    self.answer_callback_query(cq.id)
                except SplusError:
                    pass
            with self._state_lock:
                self._answered.discard(cq.id)

    def _safe_call(self, func, arg):
        try:
            func(arg)
        except Exception:
            log.error("خطا در هندلر %s:\n%s", getattr(func, "__name__", func), traceback.format_exc())

    # ------------------------------------------------------------------
    # اجرا: Long polling
    # ------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._running

    def start(self, allowed_updates: Optional[List[str]] = None, poll_timeout: int = 30):
        if threading.current_thread() is threading.main_thread():
            def on_term(*_):
                raise KeyboardInterrupt
            with contextlib.suppress(ValueError, OSError):
                signal.signal(signal.SIGTERM, on_term)
        self.run(poll_timeout=poll_timeout, allowed_updates=allowed_updates)

    def _begin(self):
        with self._state_lock:
            if self._running:
                raise SplusError("بات هم‌اکنون در حال اجراست")
            self._running = True
            self._stop_event.clear()

    def run(self, poll_timeout: int = 30, drop_pending: bool = False,
            allowed_updates: Optional[List[str]] = None):
        self._begin()
        pool = _Pool(self)
        try:
            try:
                self.me()
            except SplusError as e:
                if e.error_code == 401:
                    raise
                log.warning("getMe ناموفق: %s", e)

            try:
                if (self.get_webhook_info() or {}).get("url"):
                    log.info("وب‌هوک فعال بود؛ حذف شد تا getUpdates کار کند.")
                    self.delete_webhook(drop_pending_updates=drop_pending)
            except SplusError as e:
                log.warning("بررسی وب‌هوک ناموفق: %s", e)

            if drop_pending:
                self._offset = 0

            log.info("ربات شروع به کار کرد...")
            failures = 0
            while not self._stop_event.is_set():
                try:
                    updates = self.get_updates(offset=self._offset or None, timeout=poll_timeout,
                                               allowed_updates=allowed_updates)
                except SplusError as e:
                    if e.error_code == 401:
                        raise
                    log.warning("خطا در دریافت آپدیت: %s", e)
                    self._stop_event.wait(_backoff(failures))
                    failures += 1
                    continue
                except Exception:
                    log.error(traceback.format_exc())
                    self._stop_event.wait(_backoff(failures))
                    failures += 1
                    continue

                failures = 0
                for u in updates or []:
                    if u["update_id"] < self._offset:
                        continue
                    if not pool.submit(u):
                        break
                    self._offset = u["update_id"] + 1
        except KeyboardInterrupt:
            pass
        finally:
            pool.stop(self.shutdown_timeout)
            with self._state_lock:
                self._running = False
            self.close()
            log.info("ربات متوقف شد.")

    def stop(self):
        self._stop_event.set()

    # ------------------------------------------------------------------
    # اجرا: Webhook
    # ------------------------------------------------------------------
    def run_webhook(self, public_url: str, port: int = 8080, host: str = "0.0.0.0",
                    secret_path: Optional[str] = None, set_hook: bool = True,
                    secret_token: Optional[str] = None, cert_file: Optional[str] = None,
                    key_file: Optional[str] = None, **set_kw):
        self._begin()
        pool = _Pool(self)
        path = "/" + (secret_path or self.token.replace(":", "_") or secrets.token_urlsafe(16)).lstrip("/")
        full_url = public_url.rstrip("/") + path
        bot = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, status: int, body: bytes = b""):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self):
                self._reply(200, b"ok") if self.path == "/healthz" else self._reply(404)

            def do_POST(self):
                if self.path != path:
                    return self._reply(404)
                if secret_token:
                    got = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
                    if not hmac.compare_digest(got.encode(), secret_token.encode()):
                        return self._reply(403, b"forbidden")
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    if length > 2 * 1024 * 1024:
                        return self._reply(413)
                    update = json.loads(self.rfile.read(length) or b"{}", object_hook=Obj)
                except Exception:
                    return self._reply(400)
                self._reply(200)
                pool.submit(update)

            def log_message(self, *a):
                pass

        srv = None
        try:
            try:
                self.me()
            except SplusError as e:
                log.warning("getMe ناموفق: %s", e)

            if set_hook:
                self.set_webhook(full_url, secret_token=secret_token, **set_kw)
                log.info("وب‌هوک تنظیم شد (آدرس کامل محرمانه است).")

            srv = ThreadingHTTPServer((host, port), Handler)
            srv.daemon_threads = True
            if cert_file and key_file:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain(cert_file, key_file)
                srv.socket = ctx.wrap_socket(srv.socket, server_side=True)

            threading.Thread(target=lambda: (self._stop_event.wait(), srv.shutdown()),
                             daemon=True).start()
            log.info("سرور وب‌هوک روی %s:%s", host, port)
            srv.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            pass
        finally:
            self._stop_event.set()
            if srv is not None:
                srv.server_close()
            pool.stop(self.shutdown_timeout)
            with self._state_lock:
                self._running = False
            self.close()
