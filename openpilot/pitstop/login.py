"""PitStop's optional lock (PitStopLock, off by default): a 6-digit code shown on the comma's own screen, typed once per browser.

Whoever can see the comma's screen may use PitStop, whoever is only on the same Wi-Fi may not. A browser that gave the
code gets a cookie for a year. A new code (made on the comma) signs every browser out.
"""
import hashlib
import hmac
import logging
import os
import secrets
import time

from aiohttp import web

from .constants import PITSTOP_DATA_DIR

logger = logging.getLogger("pitstop")

CODE_KEY = "PitStopCode"
LOCK_KEY = "PitStopLock"
COOKIE = "pitstop_login"
YEAR_S = 365 * 24 * 3600
OPEN_PATHS = ("/login", "/online/status.html")  # the second one is a Tesla checking the hotspot, see fathership.py
MAX_WRONG = 5
WAIT_S = 60.
MAX_ADDRESSES = 1000

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PitStop</title><style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0d10;color:#fff;font:20px system-ui,sans-serif}}
form{{width:min(360px,88vw);text-align:center}} h1{{font-size:30px;margin:0 0 8px}} p{{color:#c4cad3;margin:0 0 22px;line-height:1.4}}
input,button{{box-sizing:border-box;width:100%;font:inherit;border-radius:12px;border:0;padding:16px}}
input{{font-size:34px;text-align:center;letter-spacing:.3em;background:#20262e;color:#fff;margin-bottom:12px}}
button{{background:#409cff;color:#04121f;font-weight:600}} .bad{{color:#ff9a8f}}</style>
<form method="post" action="/login"><h1>PitStop</h1>
<p>Type the 6-digit code from the comma's screen: Settings, Developer, PitStop code.</p>
<input name="code" inputmode="numeric" autocomplete="off" maxlength="6" autofocus aria-label="Code">
<input type="hidden" name="next" value="{next}"><button>Open</button><p class="bad" role="alert" style="margin-top:16px">{error}</p></form></html>"""


def new_code() -> str:
  return f"{secrets.randbelow(10 ** 6):06d}"


def safe_next(path: str) -> str:
  """Only a plain path on this server, so the login can't be used to send someone elsewhere."""
  ok = path.startswith("/") and not path.startswith("//") and all(c.isalnum() or c in "/-_." for c in path)
  return path if ok and path != "/login" else "/"


class Login:
  def __init__(self, params, data_dir: str = PITSTOP_DATA_DIR):
    self.params = params
    self.wrong: dict[str, tuple[int, float]] = {}  # address: wrong codes, when it may try again
    self.secret = self._secret(os.path.join(data_dir, "login_secret"))

  @staticmethod
  def _secret(path: str) -> bytes:
    try:
      with open(path, "rb") as f:
        secret = f.read()
      if len(secret) == 32:
        return secret
    except OSError:
      pass
    secret = secrets.token_bytes(32)
    try:
      with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(secret)
    except OSError:
      logger.exception("the login secret can't be saved: browsers have to give the code again after a restart")
    return secret

  def code(self) -> str:
    code = self.params.get(CODE_KEY)
    if not code:
      code = new_code()
      self.params.put(CODE_KEY, code, block=True)  # saved before anyone can be asked for it
    return code

  def token(self) -> str:
    return hmac.new(self.secret, self.code().encode(), hashlib.sha256).hexdigest()

  def signed_in(self, request) -> bool:
    return hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), self.token().encode())

  async def page(self, request):
    return self._page(request.query.get("next", "/"))

  @staticmethod
  def _page(next_path: str, error: str = "", status: int = 200):
    return web.Response(text=PAGE.format(next=safe_next(next_path), error=error), content_type="text/html", status=status,
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

  async def submit(self, request):
    form = await request.post()
    next_path, now, address = str(form.get("next", "/")), time.monotonic(), request.remote or ""
    wrong, wait_until = self.wrong.get(address, (0, float("-inf")))
    if now < wait_until:
      return self._page(next_path, "Too many wrong codes. Wait a minute, then try again.", 429)
    if not hmac.compare_digest(str(form.get("code", "")).strip().encode(), self.code().encode()):
      if len(self.wrong) >= MAX_ADDRESSES:
        self.wrong.clear()
      self.wrong[address] = (0, now + WAIT_S) if wrong + 1 >= MAX_WRONG else (wrong + 1, wait_until)
      return self._page(next_path, "That code is not right.", 403)
    self.wrong.pop(address, None)
    response = web.Response(status=303, headers={"Location": safe_next(next_path)})
    response.set_cookie(COOKIE, self.token(), max_age=YEAR_S, httponly=True, samesite="Strict", path="/")
    return response


def login_middleware(login: Login):
  @web.middleware
  async def middleware(request, handler):
    if not login.params.get_bool(LOCK_KEY) or request.path in OPEN_PATHS or login.signed_in(request):
      return await handler(request)
    if request.path.startswith("/api/") or request.method not in ("GET", "HEAD"):
      return web.json_response({"error": "sign in to PitStop first", "login": "/login"}, status=401)
    raise web.HTTPSeeOther(f"/login?next={safe_next(request.path)}")
  return middleware
