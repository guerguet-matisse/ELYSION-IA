"""Certificat TLS auto-signé pour un déploiement interne (nécessite le paquet « cryptography », déjà dans le venv du backend).
   python infrastructure/scripts/make_cert.py [--host elysion.entreprise.local] [--ip 192.168.1.10]
   Production : préférez un certificat de votre autorité interne ; placez-le dans certs/server.crt et certs/server.key."""
import argparse
import datetime
import ipaddress
import os
import sys
from pathlib import Path


def make_cert(out: Path, hosts: list[str], ips: list[str], days: int = 825) -> tuple[Path, Path]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ELYSION"), x509.NameAttribute(NameOID.COMMON_NAME, hosts[0])])
    san = [x509.DNSName(h) for h in dict.fromkeys(hosts)] + [x509.IPAddress(ipaddress.ip_address(i)) for i in dict.fromkeys(ips)]
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    out.mkdir(parents=True, exist_ok=True)
    crt, k = out / "server.crt", out / "server.key"
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    k.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    try:
        os.chmod(k, 0o644)  # lu par l'utilisateur non root de Nginx dans le conteneur ; le dossier certs/ doit rester privé
    except OSError:
        pass
    return crt, k


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", action="append", default=[], help="nom DNS (répétable)")
    ap.add_argument("--ip", action="append", default=[], help="adresse IP (répétable)")
    ap.add_argument("--days", type=int, default=825)
    ap.add_argument("--out", default="certs")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if (out / "server.crt").exists() and not a.force:
        print(f"{out}/server.crt existe déjà : rien n'a été modifié (--force pour remplacer).", file=sys.stderr)
        return 1
    hosts = ["localhost"] + [h for h in a.host if h != "localhost"]
    crt, _ = make_cert(out, hosts, ["127.0.0.1", "::1"] + a.ip, a.days)
    print(f"Certificat créé : {crt} (valable {a.days} jours ; noms : {', '.join(hosts)} ; IP : {', '.join(['127.0.0.1'] + a.ip)}).")
    import hashlib
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    der = x509.load_pem_x509_certificate(crt.read_bytes()).public_bytes(Encoding.DER)
    print(f"Empreinte SHA-256 (affichée aussi dans ELYSION › Paramètres › Mes PC) : {hashlib.sha256(der).hexdigest().upper()}")
    print("Auto-signé : les navigateurs afficheront un avertissement tant qu'il n'est pas approuvé (ou remplacez-le par celui de votre autorité interne).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
