import datetime
import functools
import io
import json
import os
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openpilot.system.webrtc import opview_web


def _zip(files: dict[str, str]) -> bytes:
  buf = io.BytesIO()
  with zipfile.ZipFile(buf, "w") as z:
    for name, text in files.items():
      z.writestr(name, text)
  return buf.getvalue()


@pytest.fixture
def served(tmp_path):
  """a local web server for downloads: put files in the returned folder, fetch them at the returned url"""
  folder = tmp_path / "srv"
  folder.mkdir()
  server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(SimpleHTTPRequestHandler, directory=str(folder)))
  threading.Thread(target=server.serve_forever, daemon=True).start()
  yield folder, f"http://127.0.0.1:{server.server_address[1]}"
  server.shutdown()


def test_installs_and_replaces_the_app(tmp_path, served):
  folder, url = served
  web_dir = str(tmp_path / "opview-web")
  assert opview_web.installed_version(web_dir) is None

  (folder / "a.zip").write_bytes(_zip({"index.html": "one", "version.json": json.dumps({"version": "0.2.2"})}))
  opview_web.install(f"{url}/a.zip", web_dir)
  assert opview_web.installed_version(web_dir) == "0.2.2"

  (folder / "b.zip").write_bytes(_zip({"index.html": "two", "assets/x.txt": "x"}))
  opview_web.install(f"{url}/b.zip", web_dir)
  assert opview_web.installed_version(web_dir) == ""  # an app without a version.json
  assert open(os.path.join(web_dir, "web", "index.html")).read() == "two"
  assert not os.path.exists(os.path.join(web_dir, "web", "version.json"))  # nothing left from the old app
  assert sorted(os.listdir(web_dir)) == ["web"]


@pytest.mark.parametrize("files", [{"../evil.html": "x", "index.html": "y"}, {"readme.txt": "no app here"}])
def test_a_bad_zip_leaves_the_installed_app(tmp_path, served, files):
  folder, url = served
  web_dir = str(tmp_path / "opview-web")
  (folder / "good.zip").write_bytes(_zip({"index.html": "good"}))
  opview_web.install(f"{url}/good.zip", web_dir)

  (folder / "bad.zip").write_bytes(_zip(files))
  with pytest.raises(ValueError):
    opview_web.install(f"{url}/bad.zip", web_dir)
  assert open(os.path.join(web_dir, "web", "index.html")).read() == "good"
  assert not (tmp_path / "evil.html").exists()


def test_finds_the_web_app_in_a_release(served):
  folder, url = served
  (folder / "release.json").write_text(json.dumps({"tag_name": "v0.2.3", "assets": [
    {"name": "RiView-0.2.3.apk", "browser_download_url": "https://example.com/app.apk"},
    {"name": "RiView-web-0.2.3.zip", "browser_download_url": "https://example.com/web.zip"},
  ]}))
  assert opview_web.latest_release(f"{url}/release.json") == ("v0.2.3", "https://example.com/web.zip")

  (folder / "apk-only.json").write_text(json.dumps({"tag_name": "v0.2.2", "assets": [{"name": "RiView-0.2.2.apk"}]}))
  with pytest.raises(ValueError):
    opview_web.latest_release(f"{url}/apk-only.json")


def test_serves_the_app_or_says_it_is_missing(tmp_path):
  root = tmp_path / "web"
  root.mkdir()
  server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(opview_web.Handler, directory=str(root)))
  threading.Thread(target=server.serve_forever, daemon=True).start()
  base = f"http://127.0.0.1:{server.server_address[1]}"
  try:
    with urllib.request.urlopen(f"{base}/") as resp:
      assert b"isn't on this comma yet" in resp.read()

    (root / "index.html").write_text("riview")
    with urllib.request.urlopen(f"{base}/") as resp:
      assert resp.read() == b"riview"
      assert resp.headers["Cache-Control"] == "no-cache"

    with pytest.raises(urllib.error.HTTPError) as e:
      urllib.request.urlopen(urllib.request.Request(f"{base}/other", data=b"{}"))
    assert e.value.code == 404
  finally:
    server.shutdown()


def test_app_url():
  assert opview_web.app_url("192.168.1.20") == "http://192.168.1.20:5050"
  assert opview_web.secure_url() == f"https://{socket.gethostname()}.local:5443"


def test_makes_a_certificate_iphones_trust_and_keeps_it(tmp_path):
  from cryptography import x509
  web_dir = str(tmp_path / "opview-web")
  cert, key = opview_web.tls_files(web_dir)
  assert not cert.startswith(opview_web.web_root(web_dir))  # install() swaps web_root whole
  assert os.stat(key).st_mode & 0o777 == 0o600
  crt = x509.load_pem_x509_certificate(open(cert, "rb").read())
  assert crt.subject.rfc4514_string() == f"CN=RiView on {socket.gethostname()}" and crt.issuer == crt.subject
  assert crt.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
  assert crt.extensions.get_extension_for_class(x509.BasicConstraints).value.path_length == 0  # signs nothing else
  # vouches only for this comma's own name, not any website
  assert crt.extensions.get_extension_for_class(x509.NameConstraints).value.permitted_subtrees == \
    [x509.DNSName(f"{socket.gethostname()}.local")]
  assert crt.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName) == \
    [f"{socket.gethostname()}.local"]
  assert (crt.not_valid_after_utc - crt.not_valid_before_utc).days <= 825

  before = open(cert, "rb").read()
  assert opview_web.tls_files(web_dir) == (cert, key)
  assert open(cert, "rb").read() == before


def test_replaces_a_certificate_without_the_name_constraint(tmp_path):
  from cryptography import x509
  from cryptography.hazmat.primitives import hashes, serialization
  from cryptography.hazmat.primitives.asymmetric import ec
  web_dir = str(tmp_path / "opview-web")
  cert, _ = opview_web.tls_files(web_dir)
  pk = ec.generate_private_key(ec.SECP256R1())
  name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "old")])
  now = datetime.datetime.now(datetime.UTC)
  old = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(pk.public_key()).serial_number(1)
         .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
         .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(pk, hashes.SHA256()))
  open(cert, "wb").write(old.public_bytes(serialization.Encoding.PEM))
  opview_web.tls_files(web_dir)
  crt = x509.load_pem_x509_certificate(open(cert, "rb").read())
  assert crt.extensions.get_extension_for_class(x509.NameConstraints)


def test_serves_the_app_on_https_and_the_setup_page_on_http(tmp_path):
  root = tmp_path / "web"
  root.mkdir()
  (root / "index.html").write_text("riview")
  cert, key = opview_web.tls_files(str(tmp_path))
  ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
  ctx.load_cert_chain(cert, key)
  https = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(opview_web.Handler, directory=str(root)))
  https.socket = ctx.wrap_socket(https.socket, server_side=True, do_handshake_on_connect=False)
  setup = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(opview_web.SetupHandler, cert=cert))
  for server in (https, setup):
    threading.Thread(target=server.serve_forever, daemon=True).start()
  client = ssl.create_default_context(cafile=cert)
  client.check_hostname = False  # the certificate names <host>.local, the test connects to 127.0.0.1
  base = f"http://127.0.0.1:{setup.server_address[1]}"
  try:
    with urllib.request.urlopen(f"https://127.0.0.1:{https.server_address[1]}/", context=client) as resp:
      assert resp.read() == b"riview"

    with urllib.request.urlopen(f"{base}/riview.cer") as resp:
      assert resp.headers["Content-Type"] == "application/x-x509-ca-cert"
      assert resp.read() == ssl.PEM_cert_to_DER_cert(open(cert).read())

    with urllib.request.urlopen(f"{base}/") as resp:
      page = resp.read().decode()
      assert resp.headers["Cache-Control"] == "no-cache"
    assert "href='/riview.cer'" in page and f"href='{opview_web.secure_url()}'" in page
  finally:
    https.shutdown()
    setup.shutdown()


def test_installer_reports_how_the_download_went(tmp_path, served, monkeypatch):
  folder, url = served
  (folder / "web.zip").write_bytes(_zip({"index.html": "app"}))
  monkeypatch.setattr(opview_web, "latest_release", lambda: ("v0.2.3", f"{url}/web.zip"))
  installer = opview_web.Installer(str(tmp_path / "opview-web"))
  installer.start()
  while installer.busy:
    time.sleep(0.01)
  assert installer.status == "Downloaded RiView v0.2.3"

  monkeypatch.setattr(opview_web, "latest_release", lambda: (_ for _ in ()).throw(ValueError("no web app in the release")))
  installer.start()
  while installer.busy:
    time.sleep(0.01)
  assert installer.status == "Download failed: no web app in the release"
