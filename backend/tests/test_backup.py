import datetime as dt
import importlib.util
import io
import json
import struct
import sys
from pathlib import Path
import httpx
import pytest
import yaml
from app.core.config import Settings
from app.services.health import system_health

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infrastructure" / "backup"))
import bkcrypt  # noqa: E402
from bkcrypt import BackupCryptoError, decrypt_stream, encrypt_stream, new_key, parse_key  # noqa: E402


def mod(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


backupd = mod("infrastructure/backup/backupd.py", "backupd")
backup = mod("infrastructure/scripts/backup.py", "backup_script")
restore = mod("infrastructure/scripts/restore.py", "restore_script")
init_env = mod("infrastructure/scripts/init_env.py", "init_env3")
KEY = parse_key(new_key())
DUMP = b"PGDMP" + bytes(range(256)) * 40  # ~10 Ko
FAKE = [sys.executable, "-c", f"import sys; sys.stdout.buffer.write({DUMP!r})"]


def enc(data: bytes, chunk=1000) -> bytes:
    out = io.BytesIO(); encrypt_stream(io.BytesIO(data), out, KEY, chunk); return out.getvalue()


def dec(blob: bytes, key=KEY, chunk=1000) -> bytes:
    return b"".join(bkcrypt.decrypt_iter(io.BytesIO(blob), key, chunk))


@pytest.mark.parametrize("n", [0, 1, 999, 1000, 1001, 5000, 12345])
def test_roundtrip_any_size(n):
    data = bytes((i * 7) % 251 for i in range(n))
    blob = enc(data)
    assert dec(blob) == data and data[:50] not in blob[22:] if n >= 50 else dec(blob) == data


def records(blob):
    pos, out = bkcrypt.HEADER, []
    while pos < len(blob):
        (n,) = struct.unpack(">I", blob[pos:pos + 4]); out.append(blob[pos:pos + 4 + n]); pos += 4 + n
    return blob[:bkcrypt.HEADER], out


def test_tampering_truncation_reordering_and_wrong_key_are_detected():
    blob = enc(b"A" * 3500)  # 4 blocs
    head, rec = records(blob)
    assert len(rec) == 4
    bad = bytearray(blob); bad[100] ^= 1
    cases = {"modifié": bytes(bad), "dernier bloc retiré": head + b"".join(rec[:-1]), "blocs échangés": head + rec[1] + rec[0] + rec[2] + rec[3],
             "coupé en plein bloc": blob[:-5], "bloc dupliqué": head + rec[0] + rec[0] + rec[1] + rec[2] + rec[3]}
    for what, b in cases.items():
        with pytest.raises(BackupCryptoError):
            dec(b); pytest.fail(what)
    with pytest.raises(BackupCryptoError, match="mauvaise clé"):
        dec(blob, parse_key(new_key()))
    with pytest.raises(BackupCryptoError, match="pas une sauvegarde"):
        dec(b"PGDMP plain")
    with pytest.raises(BackupCryptoError):
        parse_key("trop-court")
    assert enc(b"x") != enc(b"x")  # nonce aléatoire : jamais deux fois le même chiffré


def test_load_key_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ELYSION_BACKUP_KEY", raising=False)
    k = new_key()
    f = tmp_path / ".env"; f.write_text(f"﻿A=1\nELYSION_BACKUP_KEY={k}\n", encoding="utf-8")
    assert bkcrypt.load_key(str(f)) == parse_key(k)
    assert bkcrypt.load_key(str(tmp_path / "absent")) is None


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setattr(backupd, "STATE", [tmp_path / "state" / "status.json", tmp_path / "bk" / "status.json"])
    return tmp_path / "bk"


def clock(*times):
    it = iter(times)
    return lambda: next(it)


def test_service_backup_verify_rotate_and_status(svc):
    t = [dt.datetime(2026, 12, d, 2, 30, tzinfo=dt.timezone.utc) for d in (1, 2, 3)]
    for x in t:
        st = backupd.run_once(FAKE, svc, keep=2, key=KEY, clock=clock(x, x + dt.timedelta(seconds=5)))
    files = backupd.backups(svc)
    assert [f.name for f in files] == ["elysion-20261202-023000.dump.enc", "elysion-20261203-023000.dump.enc"]
    with open(files[-1], "rb") as f:
        out = io.BytesIO(); decrypt_stream(f, out, KEY)
    assert out.getvalue() == DUMP and b"PGDMP" not in files[-1].read_bytes()  # chiffré sur le disque
    assert st["last_error"] is None and st["count"] == 2 and st["last_plain_size"] == len(DUMP) and st["disk_total"] > 0
    assert json.loads((svc.parent / "state" / "status.json").read_text())["last_file"] == files[-1].name
    assert not list(svc.glob("*.part"))


def test_service_failures_keep_previous_success(svc):
    ok = backupd.run_once(FAKE, svc, key=KEY)
    st = backupd.run_once([sys.executable, "-c", "import sys; sys.stderr.write('connexion refusée'); sys.exit(1)"], svc, key=KEY)
    assert "connexion refusée" in st["last_error"] and st["last_success"] == ok["last_success"] and st["count"] == 1
    st = backupd.run_once([sys.executable, "-c", "import sys; sys.stdout.write('pas un dump')"], svc, key=KEY)
    assert "pg_dump" in st["last_error"] and st["count"] == 1  # contenu vérifié avant d'être conservé
    st = backupd.run_once(FAKE, svc, key=None)
    assert "ELYSION_BACKUP_KEY absente" in st["last_error"] and st["count"] == 1  # jamais en clair
    assert not list(svc.glob("*.part"))


def test_schedule_and_healthcheck():
    t = dt.datetime(2026, 12, 13, 1, 0).astimezone()
    assert backupd.next_run(t, "02:30").hour == 2 and backupd.next_run(t, "02:30").day == 13
    assert backupd.next_run(t.replace(hour=3), "02:30").day == 14
    now = dt.datetime.now(dt.timezone.utc)
    assert backupd.healthy({"last_success": (now - dt.timedelta(hours=2)).isoformat()})
    assert not backupd.healthy({"last_success": (now - dt.timedelta(hours=30)).isoformat()}) and not backupd.healthy({})


def test_manual_scripts_encrypted_roundtrip(tmp_path):
    f = backup.run_backup(tmp_path, keep=3, exec_prefix=FAKE, pg_args=[], key=KEY)
    assert f.name.endswith(".dump.enc")
    target = tmp_path / "restored.bin"
    sink = [sys.executable, "-c", f"import sys; open({str(target)!r}, 'wb').write(sys.stdin.buffer.read())"]
    restore.run_restore(f, exec_prefix=sink, pg_args=[], stop=[], start=[], key=KEY)
    assert target.read_bytes() == DUMP
    marker = tmp_path / "stopped"
    stop = [[sys.executable, "-c", f"open({str(marker)!r}, 'w')"]]
    with pytest.raises(RuntimeError, match="mauvaise clé"):
        restore.run_restore(f, exec_prefix=sink, pg_args=[], stop=stop, start=[], key=parse_key(new_key()))
    with pytest.raises(RuntimeError, match="introuvable"):
        restore.run_restore(f, exec_prefix=sink, pg_args=[], stop=stop, start=[], key=None)
    assert not marker.exists()  # rien n'est arrêté tant que la sauvegarde n'est pas validée


def test_init_env_adds_backup_key_once(tmp_path, capsys):
    f = tmp_path / ".env"; f.write_text("ELYSION_SECRET_KEY=x", encoding="utf-8")
    assert init_env.main(["--out", str(f), "--add-backup-key"]) == 0
    k1 = f.read_text(encoding="utf-8")
    assert k1.startswith("ELYSION_SECRET_KEY=x\n") and k1.count("ELYSION_BACKUP_KEY=") == 1
    parse_key(k1.split("ELYSION_BACKUP_KEY=")[1].strip())
    assert init_env.main(["--out", str(f), "--add-backup-key"]) == 0 and f.read_text(encoding="utf-8") == k1
    assert init_env.main(["--out", str(tmp_path / "absent"), "--add-backup-key"]) == 1
    parse_key(dict(l.split("=", 1) for l in init_env.build_env().splitlines() if "=" in l and not l.startswith("#"))["ELYSION_BACKUP_KEY"])


def test_compose_backup_service_is_isolated():
    c = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    b = c["services"]["backup"]
    assert b["networks"] == ["internal"] and "ports" not in b
    assert "backupstate:/backup-state:ro" in c["services"]["backend"]["volumes"]  # l'application lit l'état sans pouvoir l'écrire
    assert b["environment"]["ELYSION_BACKUP_KEY"] == "${ELYSION_BACKUP_KEY:-}"
    df = (ROOT / "infrastructure/docker/backup.Dockerfile").read_text(encoding="utf-8")
    assert "FROM pgvector/pgvector:pg16" in df and "USER postgres" in df and "HEALTHCHECK" in df


OLLAMA_OK = httpx.MockTransport(lambda r: httpx.Response(200, json={"models": [{"name": "qwen3-4b-elysion:latest"}, {"name": "bge-m3:latest"}]}))


def health(db, tmp_path, status=None, **kw):
    p = tmp_path / "status.json"
    if status is not None:
        p.write_text(json.dumps(status), encoding="utf-8")
    s = Settings(secret_key="k" * 40, backup_status_file=str(p), **kw)
    return system_health(db, s, ollama_transport=OLLAMA_OK)


def lvl(h, cid):
    return next(c for c in h["checks"] if c["id"] == cid)["level"]


def test_health_levels(db, tmp_path):
    now = dt.datetime.now(dt.timezone.utc)
    iso = lambda h: (now - dt.timedelta(hours=h)).isoformat()
    good = {"last_success": iso(3), "last_attempt": iso(3), "count": 7, "disk_free": 200e9, "disk_total": 500e9}
    h = health(db, tmp_path, good)
    assert h["status"] == "ok" and lvl(h, "backups") == "ok" and lvl(h, "disk") == "ok" and lvl(h, "ai") == "ok"
    assert lvl(health(db, tmp_path, {**good, "last_success": iso(30), "last_attempt": iso(30)}), "backups") == "warn"
    assert lvl(health(db, tmp_path, {**good, "last_success": iso(100), "last_attempt": iso(100)}), "backups") == "error"
    h = health(db, tmp_path, {**good, "last_attempt": iso(1), "last_error": "disque plein"})
    assert lvl(h, "backups") == "error" and "disque plein" in next(c["detail"] for c in h["checks"] if c["id"] == "backups")
    assert lvl(health(db, tmp_path, None), "backups") == "error"  # aucune sauvegarde jamais faite
    assert lvl(health(db, tmp_path, {**good, "disk_free": 3e9, "disk_total": 20e9}), "disk") == "warn"
    assert lvl(health(db, tmp_path, {**good, "disk_free": 1e9, "disk_total": 20e9}), "disk") == "error"
    h = system_health(db, Settings(secret_key="k" * 40), ollama_transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert lvl(h, "backups") == "off" and lvl(h, "ai") == "error" and h["status"] == "error"


def test_health_api_admin_only(client, db, tmp_path):
    from test_demo import demo  # noqa: F401
    from app.core.config import get_settings
    from app.demo import DOMAIN, seed_demo
    seed_demo(db, password="Demo-pass-2026")
    client.app.dependency_overrides[get_settings] = lambda: Settings(secret_key="k" * 40, ollama_url="http://127.0.0.1:9")
    tok = lambda w: {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"tenant": "Atelier Lumen (démo)", "email": f"{w}@{DOMAIN}", "password": "Demo-pass-2026"}).json()["access_token"]}
    assert client.get("/api/v1/admin/health", headers=tok("employe")).status_code == 403
    h = client.get("/api/v1/admin/health", headers=tok("direction")).json()
    assert {c["id"] for c in h["checks"]} >= {"database", "ai", "backups", "indexing"}
