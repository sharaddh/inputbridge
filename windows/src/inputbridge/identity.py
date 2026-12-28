"""A local TLS identity and a single, user-protected phone credential."""
from __future__ import annotations

import base64
import ctypes
import datetime as dt
import ipaddress
import os
import secrets
import ssl
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

QR_VERSION = 3
QR_LIFETIME = 300.0


@dataclass(frozen=True)
class Identity:
    certificate: x509.Certificate
    key: ec.EllipticCurvePrivateKey = field(repr=False)

    @classmethod
    def create(cls) -> Identity:
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "InputBridge")])
        now = dt.datetime.now(dt.timezone.utc)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )
        return cls(certificate, key)

    @property
    def pin(self) -> bytes:
        return self.certificate.fingerprint(hashes.SHA256())

    def qr_payload(self, host: str, port: int, secret: bytes, hotspot: str = "") -> dict:
        # At most 106 bytes, including a 15-character IPv4 address and 5-digit port.
        if len(secret) != 16:
            raise ValueError("Only a fresh pairing code can be displayed")
        payload = {
            "v": QR_VERSION,
            "k": base64.urlsafe_b64encode(self.pin + secret).decode("ascii"),
        }
        if hotspot:
            addresses = ipaddress.IPv4Address(host).packed + ipaddress.IPv4Address(hotspot).packed
            payload["h"] = base64.urlsafe_b64encode(addresses + port.to_bytes(2, "big")).rstrip(b"=").decode("ascii")
        else:
            payload["a"] = f"{host}:{port}"
        return payload

    def _pem(self, password: bytes | None = None) -> bytes:
        encryption = (serialization.BestAvailableEncryption(password) if password
                      else serialization.NoEncryption())
        return self.key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption
        ) + self.certificate.public_bytes(serialization.Encoding.PEM)

    def server_context(self) -> ssl.SSLContext:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.set_ciphers("ECDHE+AESGCM:ECDHE+CHACHA20")
        # Python's SSLContext requires a path. Only encrypted private key material
        # touches the filesystem, even if the process exits during load_cert_chain.
        password = secrets.token_hex(32).encode("ascii")
        with tempfile.TemporaryDirectory(prefix="inputbridge-") as folder:
            path = Path(folder) / "identity.pem"
            path.write_bytes(self._pem(password))
            context.load_cert_chain(path, password=password)
        return context


class _DataBlob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _dpapi(data: bytes, *, decrypt: bool) -> bytes:
    """Use the current Windows account, without a machine-wide or cleartext fallback."""
    if os.name != "nt":
        raise OSError("Windows DPAPI is unavailable")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_DataBlob),
    ]
    operation.restype = ctypes.c_int
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data)
    source = _DataBlob(len(data), ctypes.addressof(buf))
    result = _DataBlob()
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


def atomic_write(path: Path, data: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class PairingStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def save(self, identity: Identity, credential: bytes) -> None:
        if len(credential) != 32:
            raise ValueError("Invalid pairing credential")
        atomic_write(self.path, _dpapi(credential + identity._pem(), decrypt=False))

    def load(self) -> tuple[Identity, bytes] | None:
        if not self.path.exists():
            return None
        return self._decode(_dpapi(self.path.read_bytes(), decrypt=True))

    @staticmethod
    def _decode(raw: bytes) -> tuple[Identity, bytes]:
        key = serialization.load_pem_private_key(raw[32:], password=None)
        cert = x509.load_pem_x509_certificate(raw[32:])
        if not isinstance(key, ec.EllipticCurvePrivateKey) or cert.public_key() != key.public_key():
            raise ValueError("Invalid pairing identity")
        return Identity(cert, key), raw[:32]

    def clear(self) -> bool:
        self.path.unlink(missing_ok=True)
        return True


class LinuxPairingStore(PairingStore):
    """Keep only an opaque, random Secret Service item ID in the home directory."""

    @staticmethod
    def _secret(operation: str, item: str, data: bytes | None = None) -> bytes:
        args = ["secret-tool", operation]
        if operation == "store":
            args.append("--label=InputBridge paired phone")
        args.extend(["application", "inputbridge", "pairing", item])
        try:
            result = subprocess.run(args, input=data or b"", capture_output=True, timeout=4, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise OSError("Secret Service unavailable") from exc
        return result.stdout.strip()

    def save(self, identity: Identity, credential: bytes) -> None:
        if len(credential) != 32:
            raise ValueError("Invalid pairing credential")
        item = secrets.token_hex(16)
        self._secret("store", item, base64.b64encode(credential + identity._pem()))
        try:
            atomic_write(self.path, item.encode("ascii"))
        except OSError:
            self._secret("clear", item)
            raise

    def _item(self) -> str:
        item = self.path.read_text(encoding="ascii")
        if len(item) != 32 or len(bytes.fromhex(item)) != 16:
            raise ValueError("Invalid pairing identifier")
        return item

    def load(self) -> tuple[Identity, bytes] | None:
        if not self.path.exists():
            return None
        return self._decode(base64.b64decode(self._secret("lookup", self._item()), validate=True))

    def clear(self) -> bool:
        if not self.path.exists():
            return True
        try:
            item = self._item()
        except ValueError:
            self.path.unlink()
            return False
        # Detach the reference first. A locked or uninstalled keyring must
        # never restore an old pairing at the next successful login.
        self.path.unlink()
        try:
            self._secret("clear", item)
        except OSError:
            return False
        return True
