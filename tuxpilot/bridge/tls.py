"""Self-signed TLS certificate (created on first start) and the server SSL context.

The app pins the certificate by `cert_sha256` (SHA-256 of the DER certificate, from the pairing QR code), so there
is no CA. `spki_sha256` (base64 SHA-256 of the SubjectPublicKeyInfo, OkHttp's `sha256/...` pin format) is printed
too. Uses `cryptography`, which openpilot already ships (PyJWT[crypto]).
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import ipaddress
import os
import ssl

CERT_FILE = "cert.pem"
KEY_FILE = "key.pem"
VALID_DAYS = 20 * 365


def _generate(cert_path: str, key_path: str) -> None:
  from cryptography import x509
  from cryptography.hazmat.primitives import hashes, serialization
  from cryptography.hazmat.primitives.asymmetric import ec
  from cryptography.x509.oid import NameOID

  key = ec.generate_private_key(ec.SECP256R1())
  name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "tuxbridged"),
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "TuxPilot")])
  now = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=1)
  san = x509.SubjectAlternativeName([x509.DNSName("tuxbridge.local"),
                                     x509.IPAddress(ipaddress.IPv4Address("192.168.43.1"))])
  cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now)
          .not_valid_after(now + datetime.timedelta(days=VALID_DAYS)).add_extension(san, critical=False)
          .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
          .sign(key, hashes.SHA256()))
  key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption())
  tmp_key, tmp_cert = key_path + ".tmp", cert_path + ".tmp"
  fd = os.open(tmp_key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
  with os.fdopen(fd, "wb") as f:
    f.write(key_pem)
  with open(tmp_cert, "wb") as f:
    f.write(cert.public_bytes(serialization.Encoding.PEM))
  os.replace(tmp_key, key_path)
  os.replace(tmp_cert, cert_path)


def ensure_cert(directory: str) -> tuple[str, str]:
  """(cert path, key path); generates both on first use."""
  os.makedirs(directory, mode=0o700, exist_ok=True)
  cert_path, key_path = os.path.join(directory, CERT_FILE), os.path.join(directory, KEY_FILE)
  if not (os.path.isfile(cert_path) and os.path.isfile(key_path)):
    _generate(cert_path, key_path)
  return cert_path, key_path


def existing_cert(directory: str) -> str | None:
  """The certificate path if tuxbridged has already created cert + key in `directory`, else None. Never creates
  anything (the pairing page must not race the bridge into two different certificates)."""
  cert_path, key_path = os.path.join(directory, CERT_FILE), os.path.join(directory, KEY_FILE)
  return cert_path if os.path.isfile(cert_path) and os.path.isfile(key_path) else None


def cert_der(cert_path: str) -> bytes:
  with open(cert_path) as f:
    return ssl.PEM_cert_to_DER_cert(f.read())


def fingerprints(cert_path: str) -> dict[str, str]:
  """{"cert_sha256": hex of SHA-256(DER cert), "spki_sha256": base64 of SHA-256(SubjectPublicKeyInfo)}"""
  from cryptography import x509
  from cryptography.hazmat.primitives import serialization
  der = cert_der(cert_path)
  spki = x509.load_der_x509_certificate(der).public_key().public_bytes(
    serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
  return {"cert_sha256": hashlib.sha256(der).hexdigest(),
          "spki_sha256": base64.b64encode(hashlib.sha256(spki).digest()).decode()}


def short_fingerprint(cert_sha256: str) -> str:
  """First 8 hex digits in two groups, for a human comparison during code pairing: 'AB12 CD34'."""
  s = cert_sha256[:8].upper()
  return f"{s[:4]} {s[4:]}"


def server_context(cert_path: str, key_path: str) -> ssl.SSLContext:
  ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
  ctx.minimum_version = ssl.TLSVersion.TLSv1_2
  ctx.load_cert_chain(cert_path, key_path)
  return ctx
