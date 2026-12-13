"""Test de fumée d'une installation en marche.   python infrastructure/scripts/smoke.py [https://localhost] [http://localhost]"""
import json
import ssl
import sys
import urllib.error
import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _get(url, data=None, headers=None, follow=True):
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE  # certificat auto-signé accepté ici
    handlers = [urllib.request.HTTPSHandler(context=ctx), urllib.request.ProxyHandler({})] + ([] if follow else [_NoRedirect()])
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        r = urllib.request.build_opener(*handlers).open(req, timeout=10)
        return r.status, dict(r.headers), r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode(errors="replace")


def run(https: str, http: str | None = None) -> list[tuple[str, bool, str]]:
    out = []
    add = lambda n, ok, d="": out.append((n, bool(ok), d))
    try:
        s, h, b = _get(https + "/api/v1/health/ready")
        add("API et base de données", s == 200 and json.loads(b).get("status") == "ready", f"HTTP {s}")
        s, h, b = _get(https + "/")
        add("interface servie", s == 200 and 'id="root"' in b, f"HTTP {s}")
        low = {k.lower(): v for k, v in h.items()}
        for name in ("strict-transport-security", "content-security-policy", "x-frame-options", "x-content-type-options"):
            add(f"en-tête {name}", name in low)
        add("version de Nginx masquée", not any(c.isdigit() for c in low.get("server", "")), low.get("server", ""))
        s, _, b = _get(https + "/api/v1/auth/me")
        add("API protégée (401 sans jeton)", s == 401, f"HTTP {s}")
        s, _, b = _get(https + "/api/v1/auth/login", json.dumps({"tenant": "x", "email": "x@x.fr", "password": "x"}).encode(),
                       {"Content-Type": "application/json"})
        add("connexion invalide refusée sans détail", s == 401 and "Traceback" not in b, f"HTTP {s}")
        if http:
            s, h, _ = _get(http + "/", follow=False)
            add("HTTP redirigé vers HTTPS", s == 301 and h.get("Location", "").startswith("https://"), f"HTTP {s}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        add("joignabilité", False, f"{type(e).__name__}: {e}")
    return out


def main(argv=None) -> int:
    a = (argv if argv is not None else sys.argv[1:])
    res = run(a[0] if a else "https://localhost", a[1] if len(a) > 1 else "http://localhost")
    for n, ok, d in res:
        print(f" {'✔' if ok else '✘'} {n} {('— ' + d) if d else ''}")
    return 0 if all(ok for _, ok, _ in res) else 1


if __name__ == "__main__":
    sys.exit(main())
