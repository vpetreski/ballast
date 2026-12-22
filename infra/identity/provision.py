"""Makes every key and certificate of a local Ballast, once, before anything starts.

Each service mounts only its own folder, so a stolen gateway cannot sign an order and dispatch cannot forge a meter.
  /keys/public    keys.csv (key_id,ed25519 public key in hex) and ca.crt       everyone
  /keys/dispatch  signing.key (32-byte Ed25519 seed in hex)                    dispatch
  /keys/edge      fleet.seed, concentrator.crt/.key                            edge
  /keys/gateway   server.crt/.key                                              gateway
A device or meter key is SHA-256("<fleet.seed>|<key_id>"): ten thousand homes, one file.
"""

import datetime
import hashlib
import os
import secrets
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

KEYS = Path("/keys")
HOMES = int(os.environ["BALLAST_HOMES"])
NOW = datetime.datetime.now(datetime.UTC)


def write(path: str, data: str | bytes) -> None:
    target = KEYS / path
    target.write_bytes(data.encode() if isinstance(data, str) else data)
    target.chmod(0o644)  # readable by each container's own user; the folder mount is the boundary


def public_hex(seed: bytes) -> str:
    raw = Ed25519PrivateKey.from_private_bytes(seed).public_key()
    return raw.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def certificate(name: str, ca=None, server: bool = False):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    issuer, signer = (ca[0].subject, ca[1]) if ca else (subject, key)
    b = x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
    b = b.serial_number(x509.random_serial_number()).not_valid_before(NOW).not_valid_after(NOW + datetime.timedelta(days=365))
    b = b.add_extension(x509.BasicConstraints(ca=ca is None, path_length=0 if ca is None else None), critical=True)
    if ca:
        usage = ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH
        b = b.add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
        b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(name), x509.DNSName("localhost")]), critical=False)
        b = b.add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
    b = b.add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
    return b.sign(signer, hashes.SHA256()), key


def pem(cert, key) -> tuple[bytes, bytes]:
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return cert.public_bytes(serialization.Encoding.PEM), private


def main() -> None:
    done = KEYS / "public/keys.csv"
    if done.exists() and len(done.read_text().splitlines()) == 2 * HOMES + 1:
        print("keys already made")
        return
    dispatch, seed = secrets.token_bytes(32), secrets.token_hex(32)
    write("dispatch/signing.key", dispatch.hex())
    write("edge/fleet.seed", seed)
    ids = [f"{kind}:home-{n:05d}" for n in range(1, HOMES + 1) for kind in ("device", "meter")]
    rows = [f"dispatch,{public_hex(dispatch)}"] + [f"{i},{public_hex(hashlib.sha256(f'{seed}|{i}'.encode()).digest())}" for i in ids]
    ca = certificate("ballast-local-ca")
    write("public/ca.crt", pem(*ca)[0])
    for folder, name, server in (("gateway/server", "gateway", True), ("edge/concentrator", "concentrator", False)):
        crt, key = pem(*certificate(name, ca, server))
        write(f"{folder}.crt", crt)
        write(f"{folder}.key", key)
    write("public/keys.csv", "\n".join(rows) + "\n")  # last: its presence means the set is complete
    print(f"made keys for {HOMES} homes")


main()
