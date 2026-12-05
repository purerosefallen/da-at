"""Load SSH keys and adapt them to the vault's JWE algorithms."""

import base64
import getpass
import hashlib
import os
import warnings
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa, x25519
from jwcrypto import jwk
from nacl.exceptions import RuntimeError as SodiumError
from nacl.signing import SigningKey, VerifyKey


class VaultError(Exception):
    """An error safe to report without including credential data."""


DEFAULT_KEYS = ("id_ed25519", "id_ecdsa", "id_rsa")
RSA_WRAP = "RSA-OAEP-256"
ECDH_WRAP = "ECDH-ES+A256KW"
ECDSA_CURVES = {"secp256r1": "P-256", "secp384r1": "P-384", "secp521r1": "P-521"}
SSH_TYPES = {
    b"ssh-ed25519",
    b"ssh-rsa",
    b"ecdsa-sha2-nistp256",
    b"ecdsa-sha2-nistp384",
    b"ecdsa-sha2-nistp521",
}


def public_line(key):
    """Return the canonical OpenSSH key without the optional comment."""
    if isinstance(key, rsa.RSAPublicKey) and key.key_size < 2048:
        raise VaultError("RSA keys must have at least 2048 bits.")
    if not isinstance(key, (rsa.RSAPublicKey, ed25519.Ed25519PublicKey, ec.EllipticCurvePublicKey)):
        raise VaultError("Unsupported SSH key type.")
    if isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name not in ECDSA_CURVES:
        raise VaultError("Unsupported ECDSA curve.")
    return key.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)


def parse_public_key(data):
    lines = data.strip().splitlines()
    if len(lines) != 1 or len(lines[0].split(None, 2)) < 2:
        raise VaultError("Expected one OpenSSH public key.")
    key_type, blob = lines[0].split(None, 2)[:2]
    if key_type not in SSH_TYPES:
        raise VaultError("Unsupported SSH public key type.")
    try:
        key = serialization.load_ssh_public_key(key_type + b" " + blob)
    except (ValueError, UnsupportedAlgorithm):
        raise VaultError("Invalid SSH public key.") from None
    public_line(key)
    return key


def recipient_id(line):
    blob = base64.b64decode(line.split()[1])
    digest = base64.b64encode(hashlib.sha256(blob).digest()).rstrip(b"=")
    return "SHA256:" + digest.decode("ascii")


def wrapping_algorithm(key):
    return RSA_WRAP if isinstance(key, rsa.RSAPublicKey) else ECDH_WRAP


def ephemeral_curve(key):
    if isinstance(key, ed25519.Ed25519PublicKey):
        return "X25519"
    return ECDSA_CURVES[key.curve.name]


def as_jwk(key):
    """Use libsodium's Ed25519-to-X25519 conversion for SSH signing keys."""
    try:
        if isinstance(key, ed25519.Ed25519PublicKey):
            converted = VerifyKey(key.public_bytes_raw()).to_curve25519_public_key()
            key = x25519.X25519PublicKey.from_public_bytes(bytes(converted))
        elif isinstance(key, ed25519.Ed25519PrivateKey):
            converted = SigningKey(key.private_bytes_raw()).to_curve25519_private_key()
            key = x25519.X25519PrivateKey.from_private_bytes(bytes(converted))
        return jwk.JWK.from_pyca(key)
    except (ValueError, SodiumError):
        raise VaultError("Invalid SSH key for vault encryption.") from None


def read_public_keys(paths):
    if not paths:
        directory = Path.home() / ".ssh"
        paths = [directory / (name + ".pub") for name in DEFAULT_KEYS]
        paths = [path for path in paths if present(path)][:1]
        if not paths:
            raise VaultError("No default SSH public key found. Supply --recipient.")
    keys = {}
    for path in paths:
        try:
            data = path.expanduser().read_bytes()
        except OSError:
            raise VaultError("Could not read a recipient public key file.") from None
        key = parse_public_key(data)
        line = public_line(key)
        keys[recipient_id(line)] = (line, key)
    return keys


def present(path):
    # A dangling default symlink is a configured file and should report an error.
    return path.exists() or path.is_symlink()


def read_passphrase():
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        os.close(fd)
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass("SSH private key passphrase: ")
    except (OSError, EOFError, getpass.GetPassWarning):
        raise VaultError("Encrypted SSH private key requires a controlling terminal.") from None
    return value.encode("utf-8")


def matching_identity(paths, recipients, *, passphrase=None):
    """Try plain identities first, then unlock applicable encrypted ones."""
    if not paths:
        directory = Path.home() / ".ssh"
        paths = [directory / name for name in DEFAULT_KEYS if present(directory / name)]
        if not paths:
            raise VaultError("No default SSH private key found. Supply --identity.")

    encrypted = []
    errors = []
    for path in paths:
        path = path.expanduser()
        try:
            data = path.read_bytes()
        except OSError:
            errors.append(VaultError("Could not read an SSH private key file."))
            continue
        loader = (
            serialization.load_ssh_private_key
            if data.lstrip().startswith(b"-----BEGIN OPENSSH PRIVATE KEY-----")
            else serialization.load_pem_private_key
        )
        try:
            key = loader(data, password=None)
            kid = recipient_id(public_line(key.public_key()))
        except TypeError:
            encrypted.append((path, loader, data))
        except (ValueError, UnsupportedAlgorithm, VaultError):
            errors.append(VaultError("Invalid or unsupported SSH private key."))
        else:
            if kid in recipients:
                return kid, key

    # An adjacent public key is a hint for prompt order only. It may be stale.
    encrypted.sort(key=lambda item: not public_key_matches(item[0], recipients))
    for _, loader, data in encrypted:
        try:
            password = read_passphrase() if passphrase is None else passphrase
            key = loader(data, password=password)
            kid = recipient_id(public_line(key.public_key()))
        except VaultError as error:
            errors.append(error)
        except (TypeError, ValueError, UnsupportedAlgorithm):
            errors.append(VaultError("Could not unlock an encrypted SSH private key."))
        else:
            if kid in recipients:
                return kid, key

    if errors:
        raise errors[-1]
    raise VaultError("No SSH private key matches an authorized recipient.")


def public_key_matches(private_path, recipients):
    try:
        key = parse_public_key(private_path.with_name(private_path.name + ".pub").read_bytes())
    except (OSError, VaultError):
        return False
    return recipient_id(public_line(key)) in recipients
