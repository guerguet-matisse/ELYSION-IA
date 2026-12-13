"""Valide infrastructure/nginx/*.conf avec un vrai Nginx, un faux backend et un faux dossier d'interface."""
import importlib.util
import json
import shutil
import socket
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not shutil.which("nginx"), reason="nginx non installé")


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "infrastructure" / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


class Backend(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *a): pass

    def _send(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        Backend.seen.append(self.path)
        if self.path == "/api/v1/health/ready": return self._send(200, {"status": "ready"})
        if self.path == "/api/v1/auth/me": return self._send(401, {"detail": "Non authentifié"})
        self._send(200, {"path": self.path, "headers": dict(self.headers)})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        Backend.seen.append(self.path)
        self._send(401, {"detail": "Identifiants invalides"})


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    t = tmp_path_factory.mktemp("nginx")
    bport, hp, sp = free_port(), free_port(), free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", bport), Backend)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    dist = t / "html"; (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<!doctype html><div id="root"></div><script src="/assets/app-abc.js"></script>')
    (dist / "assets" / "app-abc.js").write_text("console.log(1)")
    load("make_cert").make_cert(t / "certs", ["localhost"], ["127.0.0.1"])
    proxy = (ROOT / "infrastructure/nginx/proxy_backend.conf").read_text().replace("http://backend:8000", f"http://127.0.0.1:{bport}")
    (t / "proxy_backend.conf").write_text(proxy)
    conf = (ROOT / "infrastructure/nginx/default.conf").read_text()
    conf = (conf.replace("listen 8080;", f"listen 127.0.0.1:{hp};").replace("listen 8443 ssl;", f"listen 127.0.0.1:{sp} ssl;")
            .replace("/etc/nginx/certs/", f"{t}/certs/").replace("/usr/share/nginx/html", str(dist))
            .replace("/etc/nginx/proxy_backend.conf", str(t / "proxy_backend.conf")))
    (t / "default.conf").write_text(conf)
    (t / "nginx.conf").write_text(f"""user root; worker_processes 1; error_log {t}/err.log; pid {t}/n.pid;
events {{ worker_connections 128; }}
http {{ include /etc/nginx/mime.types; default_type application/octet-stream; access_log off;
  client_body_temp_path {t}/b; proxy_temp_path {t}/p; fastcgi_temp_path {t}/f; uwsgi_temp_path {t}/u; scgi_temp_path {t}/s;
  include {t}/default.conf; }}""")
    chk = subprocess.run(["nginx", "-t", "-c", str(t / "nginx.conf")], capture_output=True, text=True)
    assert chk.returncode == 0, chk.stderr
    p = subprocess.Popen(["nginx", "-c", str(t / "nginx.conf"), "-g", "daemon off;"], stderr=subprocess.PIPE)
    for _ in range(50):
        try: socket.create_connection(("127.0.0.1", sp), 0.2).close(); break
        except OSError: time.sleep(0.1)
    yield type("Site", (), {"https": f"https://127.0.0.1:{sp}", "http": f"http://127.0.0.1:{hp}", "sp": sp, "conf": t / "nginx.conf"})
    p.terminate(); p.wait(5); srv.shutdown()


def get(site, path, **kw):
    return httpx.request(kw.pop("method", "GET"), site.https + path, verify=False, timeout=10, trust_env=False, **kw)


def test_redirect_health_and_spa(site):
    r = httpx.get(site.http + "/documents?x=1", follow_redirects=False, trust_env=False)
    assert r.status_code == 301 and r.headers["location"].startswith("https://") and r.headers["location"].endswith("/documents?x=1")
    assert httpx.get(site.http + "/nginx-health", trust_env=False).text == "ok\n"
    for p in ("/", "/documents", "/admin/security"):
        r = get(site, p)
        assert r.status_code == 200 and 'id="root"' in r.text
    assert get(site, "/assets/inexistant.js").status_code == 404
    assert "max-age=31536000" in get(site, "/assets/app-abc.js").headers["cache-control"]
    assert get(site, "/.env").status_code == 404 and get(site, "/assets/.git/config").status_code == 404


def test_security_headers_everywhere_and_no_version(site):
    for path in ("/", "/api/v1/health/ready", "/api/v1/auth/me", "/assets/app-abc.js"):
        h = get(site, path).headers
        assert "max-age=31536000" in h["strict-transport-security"] and h["x-content-type-options"] == "nosniff", path
        assert h["x-frame-options"] == "DENY" and "default-src 'self'" in h["content-security-policy"] and h["referrer-policy"] == "no-referrer", path
        assert not any(c.isdigit() for c in h["server"]), h["server"]


def test_proxy_overwrites_client_ip_and_limits_body(site):
    Backend.seen.clear()
    h = {k.lower(): v for k, v in get(site, "/api/v1/echo", headers={"X-Forwarded-For": "6.6.6.6", "X-Real-IP": "6.6.6.6"}).json()["headers"].items()}
    assert h["x-forwarded-for"] == "127.0.0.1" and h["x-real-ip"] == "127.0.0.1" and h["x-forwarded-proto"] == "https"
    assert get(site, "/api/v1/auth/me").status_code == 401
    assert get(site, "/api/v1/auth/login", method="POST", content=b"x" * (2 * 1024 * 1024)).status_code == 413
    assert "/api/v1/auth/login" not in Backend.seen  # jamais transmis au backend
    assert get(site, "/api/v1/conversations/c1/files", method="POST", content=b"x" * (5 * 1024 * 1024)).status_code != 413  # envoi de fichier
    assert get(site, "/api/v1/conversations/c1/files", method="POST", content=b"x" * (12 * 1024 * 1024)).status_code == 413
    assert get(site, "/api/v1/conversations/c1/messages", method="POST", content=b"x" * (2 * 1024 * 1024)).status_code == 413  # ailleurs : 1 Mo


def test_a_smoke_script_passes_against_this_setup(site):  # avant le test de limite de débit (même instance)
    res = load("smoke").run(site.https, site.http)
    assert not [(n, d) for n, ok, d in res if not ok] and len(res) >= 9
    assert load("smoke").run("https://127.0.0.1:9", None)[0][1] is False


def test_login_rate_limit_at_the_edge(site):
    codes = [get(site, "/api/v1/auth/login", method="POST", json={"tenant": "t", "email": "a@b.fr", "password": "x"}).status_code for _ in range(60)]
    assert codes[0] == 401 and codes.count(401) <= 12 and codes.count(429) >= 40
    assert get(site, "/api/v1/health/ready").status_code == 200  # le reste de l'API n'est pas affecté


def test_tls_versions(site):
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection(("127.0.0.1", site.sp)) as s, ctx.wrap_socket(s) as t:
        assert t.version() in ("TLSv1.2", "TLSv1.3")
    # un client OpenSSL moderne refuse déjà TLS 1.0/1.1 : on contrôle la configuration effective du serveur
    dump = subprocess.run(["nginx", "-T", "-c", str(site.conf)], capture_output=True, text=True).stdout
    assert [l.split()[1:] for l in dump.splitlines() if l.strip().startswith("ssl_protocols")] == [["TLSv1.2", "TLSv1.3;"]]
    assert "ssl_session_tickets off;" in dump
