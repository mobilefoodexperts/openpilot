"""RiView on a phone: the RiView web app served from the comma, and its download.

Browsers block a page from calling webrtcd on another origin, so this serves the app and proxies /stream to webrtcd from one
origin. It runs whenever opview streaming is on, so the app opens offroad too (it waits for the drive to connect). The app's
files come from RiView's latest GitHub release: Developer settings call install_latest() and show a QR code of app_url().
iPhones need the app on https (screen recording needs a secure context), with a self-signed certificate each phone trusts once:
the http port only serves the page that walks a phone through that. Standard library only, but `cryptography` makes the certificate.
From EVPilot (github.com/evpilotgo/openpilot, MIT).
"""
import datetime
import functools
import json
import os
import shutil
import socket
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer

from openpilot.common.local_network import wifi_address
from openpilot.common.time_helpers import system_time_valid
from openpilot.system.webrtc.viewer import MAX_BODY, VIEWER_HEADER

PORT = 5050
HTTPS_PORT = 5443
WEBRTCD = "http://127.0.0.1:5001/stream"
RELEASES = "https://api.github.com/repos/gerrylum/RiView/releases/latest"
ASSET_PREFIX = "RiView-web-"
WEB_DIR = "/data/opview-web" if os.path.isdir("/data") else os.path.expanduser("~/.comma/opview-web")

NOT_INSTALLED = ("<!doctype html><meta name=viewport content='width=device-width'><title>RiView</title>" +
                 "<body style='font:17px -apple-system,sans-serif;background:#0e0f10;color:#fff;padding:24px'>" +
                 "<h2>RiView isn't on this comma yet</h2><p>On the comma: Settings &rsaquo; Developer &rsaquo; RiView on your phone " +
                 "&rsaquo; Download. Then reload this page.</p>").encode()
SETUP = ("<!doctype html><meta name=viewport content='width=device-width'><title>RiView setup</title>" +
         "<body style='font:17px -apple-system,sans-serif;background:#0e0f10;color:#fff;padding:24px'>" +
         "<h2>Set up RiView on this iPhone</h2><ol>" +
         "<li>In Safari, <a style='color:#4cd964' href='/riview.cer'>download the certificate</a> and tap Allow.</li>" +
         "<li>Within a few minutes: Settings &rsaquo; General &rsaquo; VPN &amp; Device Management &rsaquo; " +
         "&ldquo;RiView on {host}&rdquo; &rsaquo; Install.</li>" +
         "<li>Then Settings &rsaquo; General &rsaquo; About &rsaquo; Certificate Trust Settings &rsaquo; turn on " +
         "&ldquo;RiView on {host}&rdquo; (it only appears once installed).</li>" +
         "<li><a style='color:#4cd964' href='{url}'>Open RiView</a>, then Share &rsaquo; Add to Home Screen.</li></ol>")


def web_root(web_dir: str = WEB_DIR) -> str:
  return os.path.join(web_dir, "web")


def tls_files(web_dir: str = WEB_DIR) -> tuple[str, str]:
  """(cert, key) of the https certificate, made on first use; kept outside web_root so install() never deletes it"""
  tls = os.path.join(web_dir, "tls")
  cert, key = os.path.join(tls, "cert.pem"), os.path.join(tls, "key.pem")
  from cryptography import x509
  from cryptography.hazmat.primitives import hashes, serialization
  from cryptography.hazmat.primitives.asymmetric import ec
  from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

  if os.path.isfile(cert) and os.path.isfile(key):
    try:  # keep it (a new one means trusting it again on every phone), unless it's from before the name constraint
      x509.load_pem_x509_certificate(open(cert, "rb").read()).extensions.get_extension_for_class(x509.NameConstraints)
      return cert, key
    except (ValueError, x509.ExtensionNotFound):
      pass

  # a certificate dated by a wrong boot clock would never be valid: wait for network or GPS time
  while not system_time_valid():
    time.sleep(1)
  host = socket.gethostname()
  pk = ec.generate_private_key(ec.SECP256R1())
  name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"RiView on {host}")])
  now = datetime.datetime.now(datetime.UTC)
  # iOS trusts a self-signed root only as a CA, and rejects a server certificate valid for more than 825 days.
  # A trusted CA could vouch for any website: the name constraint and path length limit it to this comma's own name.
  # shortcut: no renewal; after 800 days delete <dir>/tls and re-trust the new cert on each phone, upgrade if that bites
  crt = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(pk.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=800))
         .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
         .add_extension(x509.NameConstraints(permitted_subtrees=[x509.DNSName(f"{host}.local")], excluded_subtrees=None), critical=True)
         .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, content_commitment=False, key_encipherment=False,
                                      data_encipherment=False, key_agreement=False, crl_sign=False, encipher_only=False,
                                      decipher_only=False), critical=True)
         .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
         .add_extension(x509.SubjectAlternativeName([x509.DNSName(f"{host}.local")]), critical=False)
         .sign(pk, hashes.SHA256()))
  os.makedirs(tls, exist_ok=True)
  with os.fdopen(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
    f.write(pk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
  with open(cert, "wb") as f:
    f.write(crt.public_bytes(serialization.Encoding.PEM))
  return cert, key


def installed_version(web_dir: str = WEB_DIR) -> str | None:
  """the downloaded app's version, '' if it has none, None if there's no app"""
  root = web_root(web_dir)
  if not os.path.isfile(os.path.join(root, "index.html")):
    return None
  try:
    with open(os.path.join(root, "version.json")) as f:
      return str(json.load(f).get("version", ""))
  except (OSError, ValueError, AttributeError):
    return ""


def latest_release(url: str = RELEASES, timeout: float = 10) -> tuple[str, str]:
  """(tag, download url) of the web app in RiView's latest release; ValueError if that release has none"""
  req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
  with urllib.request.urlopen(req, timeout=timeout) as resp:
    release = json.load(resp)
  for asset in release.get("assets", []):
    name = asset.get("name", "")
    if name.startswith(ASSET_PREFIX) and name.endswith(".zip"):
      return release.get("tag_name", ""), asset["browser_download_url"]
  raise ValueError(f"release {release.get('tag_name', '?')} has no {ASSET_PREFIX}*.zip")


def install(zip_url: str, web_dir: str = WEB_DIR, timeout: float = 120) -> None:
  """download the app's zip and swap it in whole: a failed download leaves the installed app as it was"""
  os.makedirs(web_dir, exist_ok=True)
  new, old, root = os.path.join(web_dir, "web.new"), os.path.join(web_dir, "web.old"), web_root(web_dir)
  shutil.rmtree(new, ignore_errors=True)
  with tempfile.TemporaryFile(dir=web_dir) as tmp:
    with urllib.request.urlopen(zip_url, timeout=timeout) as resp:
      shutil.copyfileobj(resp, tmp)
    with zipfile.ZipFile(tmp) as z:
      for name in z.namelist():
        # a name like ../../etc would land outside the app's folder
        if not os.path.realpath(os.path.join(new, name)).startswith(os.path.realpath(new) + os.sep):
          raise ValueError(f"unsafe path in the zip: {name}")
      z.extractall(new)
  if not os.path.isfile(os.path.join(new, "index.html")):
    shutil.rmtree(new, ignore_errors=True)
    raise ValueError("the zip has no index.html")
  shutil.rmtree(old, ignore_errors=True)
  if os.path.isdir(root):
    os.rename(root, old)
  os.rename(new, root)
  shutil.rmtree(old, ignore_errors=True)


class Installer:
  """downloads RiView's latest web app in the background, for a settings screen: [status] is what to show while it runs and after"""
  def __init__(self, web_dir: str = WEB_DIR):
    self.web_dir = web_dir
    self.busy = False
    self.status = ""

  def start(self) -> None:
    if self.busy:
      return
    self.busy, self.status = True, "Downloading RiView..."
    threading.Thread(target=self._run, daemon=True).start()

  def _run(self) -> None:
    try:
      tag, url = latest_release()
      install(url, self.web_dir)
      self.status = f"Downloaded RiView {tag}"
    except Exception as e:  # shown on the comma's screen: no internet, no release, a bad zip
      self.status = f"Download failed: {e}"
    finally:
      self.busy = False


def local_ip() -> str | None:
  """the comma's address on its network (Wi-Fi, or its own hotspot), None if it has none"""
  if address := wifi_address():
    return address
  try:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
      s.connect(("8.8.8.8", 53))  # UDP: picks the route, sends nothing
      return s.getsockname()[0]
  except OSError:
    return None


def app_url(ip: str | None = None) -> str | None:
  ip = ip or local_ip()
  return f"http://{ip}:{PORT}" if ip else None


def secure_url() -> str:
  """the app's lasting address: the .local name survives Wi-Fi changes, and a Home Screen app is tied to its address"""
  return f"https://{socket.gethostname()}.local:{HTTPS_PORT}"


class Handler(SimpleHTTPRequestHandler):
  timeout = 30  # a phone that drops off the Wi-Fi must not hold a thread for good

  def end_headers(self):
    # check for a new app on every launch (an unchanged file is a quick 304): without this, Safari keeps an old app for hours
    self.send_header("Cache-Control", "no-cache")
    super().end_headers()

  def do_GET(self):
    if not os.path.isfile(os.path.join(self.directory, "index.html")):
      self.send_response(200)
      self.send_header("Content-Type", "text/html; charset=utf-8")
      self.send_header("Content-Length", str(len(NOT_INSTALLED)))
      self.end_headers()
      self.wfile.write(NOT_INSTALLED)
      return
    super().do_GET()

  def do_POST(self):
    if self.path != "/stream":
      self.send_error(404)
      return
    # a page on another site can only send JSON here after asking first (CORS), and this server never says yes
    length = int(self.headers.get("Content-Length", 0))
    if self.headers.get_content_type() != "application/json" or not 0 < length <= MAX_BODY:
      self.send_error(415)
      return
    body = self.rfile.read(length)
    # marked as a viewer: webrtcd would otherwise trust it as a request from the comma itself
    req = urllib.request.Request(WEBRTCD, data=body, headers={"Content-Type": "application/json", VIEWER_HEADER: "1"})
    try:
      with urllib.request.urlopen(req, timeout=10) as resp:
        status, payload = resp.status, resp.read()
    except urllib.error.HTTPError as e:
      status, payload = e.code, e.read()
    except OSError as e:  # webrtcd not running: offroad
      status, payload = 502, f"webrtcd unreachable: {e}".encode()
    self.send_response(status)
    self.send_header("Content-Type", "application/json")
    self.send_header("Content-Length", str(len(payload)))
    self.end_headers()
    self.wfile.write(payload)

  def log_message(self, *args):
    pass  # one line per file request; nobody reads it


class SetupHandler(BaseHTTPRequestHandler):
  """the http port: the certificate, and the page that sets a phone up for the app on https"""
  timeout = 30

  def __init__(self, *args, cert: str, **kwargs):
    self.cert = cert
    super().__init__(*args, **kwargs)

  def do_GET(self):
    if self.path == "/riview.cer":
      with open(self.cert) as f:
        body, kind = ssl.PEM_cert_to_DER_cert(f.read()), "application/x-x509-ca-cert"  # Safari offers it as a profile
    else:
      body, kind = SETUP.format(host=socket.gethostname(), url=secure_url()).encode(), "text/html; charset=utf-8"
    self.send_response(200)
    self.send_header("Content-Type", kind)
    self.send_header("Content-Length", str(len(body)))
    self.send_header("Cache-Control", "no-cache")
    self.end_headers()
    self.wfile.write(body)

  def log_message(self, *args):
    pass


def main():
  os.makedirs(web_root(), exist_ok=True)
  cert, key = tls_files()
  ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
  ctx.load_cert_chain(cert, key)
  https = ThreadingHTTPServer(("0.0.0.0", HTTPS_PORT), functools.partial(Handler, directory=web_root()))
  # handshake in each request's thread, not in accept(): a silent client would otherwise stall the server
  https.socket = ctx.wrap_socket(https.socket, server_side=True, do_handshake_on_connect=False)
  threading.Thread(target=https.serve_forever, daemon=True).start()
  ThreadingHTTPServer(("0.0.0.0", PORT), functools.partial(SetupHandler, cert=cert)).serve_forever()


if __name__ == "__main__":
  main()
