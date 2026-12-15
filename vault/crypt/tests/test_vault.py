import base64
from concurrent.futures import ThreadPoolExecutor
import errno
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import sys
import time

from cryptography.hazmat.primitives import serialization
from jwcrypto import jwe, jwk
import pytest
from ruamel.yaml import YAML


TOOL = Path(__file__).resolve().parents[1] / "vault.py"
sys.path.insert(0, str(TOOL.parent))

from daat_vault import IDENTITY_ENV, PASSPHRASE_ENV, VaultError, decrypt_bytes, decrypt_yaml


DESCRIPTION = "Reporting service test credentials"
SECRET = "disposable vault test value"
PLAINTEXT = (
    "# Keep this comment in full YAML output.\n"
    f'token: "{SECRET}"\n'
    'empty: ""\n'
    "pem: |\n"
    "  disposable\n"
    "  multiline\n"
    "label.with.dot: {region: north, score: 12}\n"
).encode()
SCHEMA = b"""$schema: https://json-schema.org/draft/2020-12/schema
type: object
description: Fields used by a disposable integration test
properties:
  token:
    description: A test token
    $ref: '#/$defs/text'
  empty:
    description: An optional empty literal
    type: string
  pem:
    description: A multiline field
    type: string
  label.with.dot:
    description: A literal dotted field name
    type: object
required: [token]
additionalProperties: false
$defs:
  text:
    type: string
"""


def make_key(directory, name, key_type="ed25519", bits=None, key_format="OpenSSH", password=""):
    private = directory / name
    command = ["ssh-keygen", "-q", "-t", key_type, "-N", password, "-C", "disposable fixture"]
    if bits is not None:
        command += ["-b", str(bits)]
    if key_format == "PEM":
        command += ["-m", "PEM"]
    subprocess.run([*command, "-f", str(private)], check=True, capture_output=True)
    if key_format == "PKCS8":
        passphrase = password.encode() if password else None
        key = serialization.load_ssh_private_key(private.read_bytes(), passphrase)
        encryption = (
            serialization.BestAvailableEncryption(passphrase)
            if passphrase else serialization.NoEncryption()
        )
        private.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption
        ))
    return private, directory / f"{name}.pub"


@pytest.fixture
def paths(tmp_path, monkeypatch):
    monkeypatch.delenv(IDENTITY_ENV, raising=False)
    monkeypatch.delenv(PASSPHRASE_ENV, raising=False)
    home = tmp_path / "test home"
    home.mkdir()
    schema = tmp_path / "test schema.yaml"
    schema.write_bytes(SCHEMA)
    tool_dir = tmp_path / "instance" / "vault" / "crypt"
    tool_dir.mkdir(parents=True)
    for source in TOOL.parent.glob("*.py"):
        shutil.copyfile(source, tool_dir / source.name)
    registry = tool_dir.parent / "recipients"
    registry.mkdir()
    return {
        "directory": tmp_path,
        "schema": schema,
        "record": tmp_path / "test record.yaml",
        "tool": tool_dir / TOOL.name,
        "registry": registry,
        "env": {**os.environ, "HOME": str(home)},
    }


def cli(paths, *args, data=None):
    return subprocess.run(
        [sys.executable, paths["tool"], *args],
        env=paths["env"],
        input=data,
        capture_output=True,
        start_new_session=True,
        timeout=15,
    )


def encrypt(paths, *recipients, data=PLAINTEXT, options=()):
    arguments = []
    for recipient in recipients:
        registration = register(paths, recipient)
        if registration.returncode:
            return registration
        arguments.extend(("--recipient", recipient.stem.replace(" ", "-")))
    return cli(
        paths, "encrypt", "--description", DESCRIPTION, "--schema", paths["schema"],
        "--output", paths["record"], *arguments, *options, data=data,
    )


def decrypt(paths, *options):
    return cli(paths, "decrypt", paths["record"], *options)


def register(paths, public):
    return cli(
        paths, "recipients", "register", "--public-key", public,
        "--name", public.stem.replace(" ", "-"),
    )


def sha512_id(public):
    blob = base64.b64decode(public.read_bytes().split()[1])
    return "SHA512:" + hashlib.sha512(blob).hexdigest()


def read_record(paths):
    return YAML(typ="safe", pure=True).load(paths["record"].read_text())


def save_record(paths, value):
    YAML(typ="safe", pure=True).dump(value, paths["record"])


def check_success(result):
    assert result.returncode == 0, result.stderr
    return result.stdout


def check_failure(result, reason=None):
    assert result.returncode != 0
    assert result.stdout == b""
    assert SECRET.encode() not in result.stderr
    assert b"Traceback" not in result.stderr
    if reason:
        assert reason in result.stderr


@pytest.mark.parametrize(("key_type", "bits", "key_format"), [
    ("ed25519", None, "OpenSSH"),
    ("ed25519", None, "PKCS8"),
    ("rsa", 2048, "OpenSSH"),
    ("rsa", 3072, "OpenSSH"),
    ("rsa", 4096, "OpenSSH"),
    ("rsa", 2048, "PEM"),
    ("rsa", 3072, "PKCS8"),
    ("ecdsa", 256, "OpenSSH"),
    ("ecdsa", 384, "OpenSSH"),
    ("ecdsa", 521, "OpenSSH"),
    ("ecdsa", 256, "PEM"),
    ("ecdsa", 384, "PEM"),
    ("ecdsa", 521, "PEM"),
    ("ecdsa", 521, "PKCS8"),
])
def test_openssh_keygen_sizes_and_private_key_formats(paths, key_type, bits, key_format):
    private, public = make_key(paths["directory"], "explicit", key_type, bits, key_format)
    check_success(encrypt(paths, public))
    assert check_success(decrypt(paths, "--identity", private)) == PLAINTEXT
    assert SECRET.encode() not in paths["record"].read_bytes()
    assert len(read_record(paths)["recipients"]) == 1


def test_mixed_recipients_share_one_payload(paths):
    keys = [
        make_key(paths["directory"], "reader-ed25519"),
        make_key(paths["directory"], "reader-rsa", "rsa", 2048),
        make_key(paths["directory"], "reader-ecdsa", "ecdsa", 521),
    ]
    check_success(encrypt(paths, *(public for _, public in keys), keys[0][1]))
    record = read_record(paths)
    assert list(record) == ["version", "description", "schema", "payload", "recipients"]
    assert record["description"] == DESCRIPTION
    assert record["schema"]["properties"]["token"]["description"] == "A test token"
    assert len(record["recipients"]) == 3
    assert sorted(recipient["header"]["alg"] for recipient in record["recipients"]) == [
        "ECDH-ES+A256KW", "ECDH-ES+A256KW", "RSA-OAEP-256",
    ]
    assert {row["name"] for row in record["recipients"]} == {public.stem for _, public in keys}
    assert all(row.keys() == {"name", "public_key", "header", "encrypted_key"} for row in record["recipients"])
    assert all(row["encrypted_key"] for row in record["recipients"])
    for private, public in keys:
        assert check_success(decrypt(paths, "--identity", private)) == PLAINTEXT
        row = next(row for row in record["recipients"] if row["name"] == public.stem)
        assert row["header"]["kid"] == sha512_id(public)
        assert row["public_key"] == " ".join(public.read_text().split()[:2])

    # Independent JWE serialization verifies that the exported payload is interoperable.
    rsa_key = serialization.load_ssh_private_key(keys[1][0].read_bytes(), password=None)
    raw_jwe = {
        **record["payload"],
        "recipients": [
            {"header": row["header"], "encrypted_key": row["encrypted_key"]}
            for row in record["recipients"]
            if row["header"]["alg"] == "RSA-OAEP-256"
        ],
    }
    token = jwe.JWE()
    token.deserialize(json.dumps(raw_jwe), key=jwk.JWK.from_pyca(rsa_key))
    assert token.payload == PLAINTEXT


def test_default_ssh_paths_and_explicit_override(paths):
    ssh = Path(paths["env"]["HOME"]) / ".ssh"
    ssh.mkdir()
    rsa_private, rsa_public = make_key(ssh, "id_rsa", "rsa", 2048)
    ecdsa_private, ecdsa_public = make_key(ssh, "id_ecdsa", "ecdsa", 384)
    ed_private, ed_public = make_key(ssh, "id_ed25519")
    check_failure(encrypt(paths), b"No registered local")
    for public in (ed_public, ecdsa_public, rsa_public):
        check_success(register(paths, public))
    check_success(encrypt(paths))
    assert check_success(decrypt(paths)) == PLAINTEXT
    assert check_success(decrypt(paths, "--identity", ed_private)) == PLAINTEXT
    check_failure(decrypt(paths, "--identity", rsa_private), b"matches")
    ed_public.unlink()
    check_success(encrypt(paths, options=("--replace",)))
    assert check_success(decrypt(paths, "--identity", ecdsa_private)) == PLAINTEXT
    ecdsa_public.unlink()
    check_success(encrypt(paths, options=("--replace",)))
    assert check_success(decrypt(paths)) == PLAINTEXT
    check_success(encrypt(paths, rsa_public, options=("--replace",)))
    assert check_success(decrypt(paths, "--identity", ed_private, "--identity", rsa_private)) == PLAINTEXT


def test_registration_infers_name_and_rejects_conflicts(paths):
    _, public = make_key(paths["directory"], "reader")
    _, other = make_key(paths["directory"], "other")
    register_command = ("recipients", "register", "--public-key")
    check_failure(cli(paths, *register_command, public), b"Supply --name")
    canonical = b" ".join(public.read_bytes().split()[:2])
    for comment in (b"../reader@localhost", b"reader name@localhost"):
        public.write_bytes(canonical + b" " + comment + b"\n")
        check_failure(cli(paths, *register_command, public), b"Supply --name")
    public.write_bytes(canonical + b"  reader@host.example\n")
    check_success(cli(paths, *register_command, public))
    stored = paths["registry"] / "reader.pub"
    assert stored.read_bytes() == canonical + b"\n"
    public.write_bytes(canonical + b" reader@other.example\n")
    check_success(cli(paths, *register_command, public))
    check_failure(cli(paths, *register_command, public, "--name", "alias"), b"another name")
    check_failure(cli(paths, *register_command, other, "--name", "reader"), b"already registered")
    assert stored.read_bytes() == canonical + b"\n"
    assert list(paths["registry"].iterdir()) == [stored]


def test_recipient_selection_exact_and_extra(paths):
    ssh = Path(paths["env"]["HOME"]) / ".ssh"
    ssh.mkdir()
    own, own_public = make_key(ssh, "id_ed25519")
    other, other_public = make_key(paths["directory"], "other")
    check_success(register(paths, own_public))
    check_success(register(paths, other_public))
    check_success(encrypt(paths, other_public))
    assert {row["name"] for row in read_record(paths)["recipients"]} == {"other"}
    check_failure(decrypt(paths, "--identity", own), b"matches")
    assert check_success(decrypt(paths, "--identity", other)) == PLAINTEXT
    check_failure(encrypt(paths, options=("--recipient", "unknown", "--replace")), b"not registered")
    check_success(encrypt(paths, options=(
        "--extra-recipient", "other", "--extra-recipient", "id_ed25519",
        "--extra-recipient", "other", "--replace",
    )))
    assert {row["name"] for row in read_record(paths)["recipients"]} == {"id_ed25519", "other"}
    assert check_success(decrypt(paths, "--identity", own)) == PLAINTEXT
    assert check_success(decrypt(paths, "--identity", other)) == PLAINTEXT
    own_public.unlink()
    check_success(encrypt(paths, options=("--self", "id_ed25519", "--replace")))
    assert {row["name"] for row in read_record(paths)["recipients"]} == {"id_ed25519"}


def test_selects_exact_top_level_field_and_raw_string(paths):
    private, public = make_key(paths["directory"], "reader")
    check_success(encrypt(paths, public))
    options = ("--identity", private, "--field")
    assert check_success(decrypt(paths, *options, "token", "--raw")) == SECRET.encode()
    assert check_success(decrypt(paths, *options, "empty", "--raw")) == b""
    assert check_success(decrypt(paths, *options, "pem", "--raw")) == b"disposable\nmultiline\n"
    picked = check_success(decrypt(paths, *options, "label.with.dot"))
    assert YAML(typ="safe").load(picked) == {"region": "north", "score": 12}
    check_failure(decrypt(paths, *options, "label.with.dot", "--raw"), b"string field")
    check_failure(decrypt(paths, *options, "missing"), b"field is missing")
    check_failure(decrypt(paths, "--raw"), b"requires --field")


def test_library_and_cli_share_authenticated_yaml(paths, monkeypatch):
    private, public = make_key(paths["directory"], "library reader")
    wrong, _ = make_key(paths["directory"], "different reader")
    check_success(encrypt(paths, public))
    monkeypatch.setenv(IDENTITY_ENV, str(wrong))

    record = decrypt_yaml(paths["record"], identities=[private])
    assert record["label.with.dot"] == {"region": "north", "score": 12}
    assert record["token"] == SECRET
    with pytest.raises(VaultError, match="matches"):
        decrypt_yaml(paths["record"])

    monkeypatch.setenv(IDENTITY_ENV, str(private))
    paths["env"][IDENTITY_ENV] = str(private)
    assert decrypt_bytes(paths["record"]) == check_success(decrypt(paths)) == PLAINTEXT
    assert decrypt_bytes(paths["record"], field="pem", raw=True) == b"disposable\nmultiline\n"


def test_library_and_cli_unlock_with_the_environment_passphrase(paths, monkeypatch):
    password = "disposable environment passphrase"
    private, public = make_key(paths["directory"], "locked reader", password=password)
    check_success(encrypt(paths, public))
    monkeypatch.setenv(IDENTITY_ENV, str(private))
    paths["env"][IDENTITY_ENV] = str(private)
    monkeypatch.setenv(PASSPHRASE_ENV, password)
    paths["env"][PASSPHRASE_ENV] = password
    assert decrypt_yaml(paths["record"])["token"] == SECRET
    assert check_success(decrypt(paths)) == PLAINTEXT

    monkeypatch.setenv(PASSPHRASE_ENV, "wrong passphrase")
    paths["env"][PASSPHRASE_ENV] = "wrong passphrase"
    with pytest.raises(VaultError, match="Could not unlock"):
        decrypt_yaml(paths["record"])
    check_failure(decrypt(paths), b"Could not unlock")


def test_stdin_file_form_and_atomic_replace(paths):
    private, public = make_key(paths["directory"], "reader")
    source = paths["directory"] / "caller-input.yaml"
    source.write_bytes(PLAINTEXT)
    check_success(encrypt(paths, public, data=b"", options=("--input", source)))
    original = paths["record"].read_bytes()
    check_failure(encrypt(paths, public), b"already exists")
    check_failure(encrypt(paths, public, data=b"token: false\n", options=("--replace",)), b"schema")
    assert paths["record"].read_bytes() == original
    new = PLAINTEXT.replace(b"north", b"west")
    check_success(encrypt(paths, public, data=new, options=("--replace",)))
    assert check_success(decrypt(paths, "--identity", private)) == new
    assert not list(paths["directory"].glob(".vault-*.tmp"))


def test_concurrent_create_keeps_one_complete_record(paths):
    private, public = make_key(paths["directory"], "reader")
    inputs = [b'token: "first"\n', b'token: "second"\n']
    with ThreadPoolExecutor(max_workers=2) as workers:
        outputs = list(workers.map(lambda data: encrypt(paths, public, data=data), inputs))
    assert sorted(result.returncode for result in outputs) == [0, 1]
    winner = next(i for i, result in enumerate(outputs) if result.returncode == 0)
    assert check_success(decrypt(paths, "--identity", private)) == inputs[winner]
    assert not list(paths["directory"].glob(".vault-*.tmp"))


@pytest.mark.parametrize("change", ["ciphertext", "iv", "tag", "schema", "description", "kid", "wrapped"])
def test_rejects_tampering_without_plaintext(paths, change):
    private, public = make_key(paths["directory"], "reader")
    check_success(encrypt(paths, public))
    record = read_record(paths)
    if change in ("ciphertext", "iv", "tag"):
        value = record["payload"][change]
        record["payload"][change] = ("A" if value[0] != "A" else "B") + value[1:]
    elif change == "schema":
        record["schema"]["description"] = "Altered schema"
    elif change == "description":
        record["description"] = "Altered public description"
    elif change == "kid":
        _, other = make_key(paths["directory"], "other")
        record["recipients"][0]["header"]["kid"] = sha512_id(other)
    else:
        value = record["recipients"][0]["encrypted_key"]
        record["recipients"][0]["encrypted_key"] = ("A" if value[0] != "A" else "B") + value[1:]
    save_record(paths, record)
    check_failure(decrypt(paths, "--identity", private))


@pytest.mark.parametrize("data", [
    b"token: one\ntoken: two\n",
    b"token: ok\n---\ntoken: another\n",
    b"token: &t yes\nempty: *t\n",
    b"token: 42\n",
    b"token: not a valid mapping here: wrong\n",
    b"%YAML 1.1\n---\ntoken: yes\n",
    b"token: !!python/object:dangerous {}",
    b"token: ok\nunknown: field\n",
])
def test_rejects_invalid_plaintext(paths, data):
    _, public = make_key(paths["directory"], "reader")
    check_failure(encrypt(paths, public, data=data))
    assert not paths["record"].exists()


def test_yaml_12_keeps_unquoted_yes_as_a_string(paths):
    private, public = make_key(paths["directory"], "reader")
    check_success(encrypt(paths, public, data=b"token: yes\n"))
    assert check_success(decrypt(paths, "--identity", private, "--field", "token", "--raw")) == b"yes"


@pytest.mark.parametrize(("before", "after", "reason"), [
    (b"A test token", b"''", b"description"),
    (b"additionalProperties: false", b"additionalProperties: true", b"additionalProperties"),
    (b"'#/$defs/text'", b"'https://example.invalid/schema'", b"same document"),
    (b"'#/$defs/text'", b"'#/$defs/missing'", b"does not match"),
])
def test_required_public_schema(paths, before, after, reason):
    _, public = make_key(paths["directory"], "reader")
    paths["schema"].write_bytes(SCHEMA.replace(before, after))
    check_failure(encrypt(paths, public), reason)
    assert not paths["record"].exists()


def test_authenticated_plaintext_still_requires_schema_validation(paths):
    private, public = make_key(paths["directory"], "reader", "rsa", 2048)
    check_success(encrypt(paths, public))
    record = read_record(paths)
    protected = record["payload"]["protected"]
    protected = json.loads(base64.urlsafe_b64decode(protected + "=" * (-len(protected) % 4)))
    previous = record["recipients"][0]
    key = serialization.load_ssh_public_key(public.read_bytes())
    token = jwe.JWE(b"token: 123\n", protected=protected, flattened=False)
    token.add_recipient(jwk.JWK.from_pyca(key), previous["header"])
    raw_jwe = json.loads(token.serialize())
    record["recipients"] = [{**previous, **raw_jwe.pop("recipients")[0]}]
    record["payload"] = raw_jwe
    save_record(paths, record)
    check_failure(decrypt(paths, "--identity", private), b"schema")


def test_wrong_key_and_unsupported_key_types(paths):
    private, public = make_key(paths["directory"], "reader")
    other, _ = make_key(paths["directory"], "other")
    _, undersized = make_key(paths["directory"], "small-rsa", "rsa", 1024)
    check_failure(encrypt(paths, undersized), b"2048 bits")
    unsupported = paths["directory"] / "unsupported.pub"
    unsupported.write_text("sk-ssh-ed25519@openssh.com AA==\n")
    check_failure(encrypt(paths, unsupported), b"Unsupported")
    check_success(encrypt(paths, public))
    check_failure(decrypt(paths, "--identity", other), b"matches")
    check_success(decrypt(paths, "--identity", other, "--identity", private))


def via_tty(paths, arguments, password, on_prompt=None):
    """Use an actual controlling terminal to exercise getpass with echo disabled."""
    pid, master = pty.fork()
    if pid == 0:
        os.execve(
            sys.executable, [sys.executable, str(paths["tool"]), *map(str, arguments)], paths["env"]
        )
    data = bytearray()
    sent = False
    deadline = time.monotonic() + 10
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                os.kill(pid, signal.SIGKILL)
                pytest.fail("Timed out waiting for the passphrase prompt or decrypt result")
            try:
                chunk = os.read(master, 4096)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                break
            if not chunk:
                break
            data.extend(chunk)
            if not sent and b"SSH private key passphrase: " in data:
                if on_prompt:
                    try:
                        on_prompt()
                    except BaseException:
                        os.kill(pid, signal.SIGKILL)
                        raise
                os.write(master, password.encode() + b"\n")
                sent = True
    finally:
        os.close(master)
        _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), bytes(data)


@pytest.mark.parametrize(("kind", "bits", "key_format"), [
    ("ed25519", None, "OpenSSH"),
    ("rsa", 2048, "OpenSSH"),
    ("ecdsa", 521, "OpenSSH"),
    ("rsa", 2048, "PEM"),
    ("ecdsa", 384, "PEM"),
    ("ed25519", None, "PKCS8"),
])
def test_protected_key_in_real_terminal(paths, kind, bits, key_format):
    password = "disposable test key passphrase"
    private, public = make_key(paths["directory"], "locked", kind, bits, key_format, password)
    check_success(encrypt(paths, public))
    check_failure(decrypt(paths, "--identity", private), b"controlling terminal")
    command = ("decrypt", paths["record"], "--identity", private, "--field", "token", "--raw")
    status, output = via_tty(paths, command, "incorrect fixture passphrase")
    assert status != 0 and SECRET.encode() not in output
    status, output = via_tty(paths, command, password)
    assert status == 0 and output.endswith(SECRET.encode())
    assert password.encode() not in output


def test_recipient_add_remove_and_replace(paths):
    first, first_public = make_key(paths["directory"], "first")
    second, second_public = make_key(paths["directory"], "second", "rsa", 2048)
    third, third_public = make_key(paths["directory"], "third", "ecdsa", 384)
    fourth, fourth_public = make_key(paths["directory"], "fourth")
    check_success(encrypt(paths, first_public))
    for public in (second_public, third_public, fourth_public):
        check_success(register(paths, public))
    original = read_record(paths)
    original_bytes = paths["record"].read_bytes()
    entry = paths["record"]
    base = ("recipients",)

    check_failure(cli(paths, *base, "remove", entry, "--name", "first"), b"at least one")
    check_failure(cli(paths, *base, "add", entry, "--recipient", "second", "--identity", third))
    assert paths["record"].read_bytes() == original_bytes

    check_success(cli(
        paths, *base, "add", entry, "--recipient", "second", "--recipient", "third",
        "--identity", first,
    ))
    added = read_record(paths)
    assert len(added["recipients"]) == 3
    for row in added["recipients"]:
        public = paths["registry"] / (row["name"] + ".pub")
        assert row["public_key"] == public.read_text().strip()
        assert row["header"]["kid"] == sha512_id(public)
    assert added["payload"] == original["payload"]
    assert original["recipients"][0] in added["recipients"]
    for private in (first, second, third):
        assert check_success(decrypt(paths, "--identity", private)) == PLAINTEXT

    before_duplicate = entry.read_bytes()
    check_success(cli(paths, *base, "add", entry, "--recipient", "second"))
    assert entry.read_bytes() == before_duplicate
    check_success(cli(paths, *base, "remove", entry, "--name", "first"))
    check_failure(decrypt(paths, "--identity", first))
    remaining = read_record(paths)
    assert remaining["payload"] == original["payload"]
    check_success(cli(
        paths, *base, "replace", entry, "--name", "second",
        "--recipient", "fourth", "--identity", second,
    ))
    assert read_record(paths)["payload"] == original["payload"]
    for private in (third, fourth):
        assert check_success(decrypt(paths, "--identity", private)) == PLAINTEXT
    check_failure(decrypt(paths, "--identity", second))


def test_recipient_update_does_not_overwrite_a_concurrent_removal(paths):
    password = "temporary test passphrase"
    first, first_public = make_key(paths["directory"], "first", password=password)
    _, second_public = make_key(paths["directory"], "second")
    _, third_public = make_key(paths["directory"], "third")
    check_success(encrypt(paths, first_public, second_public))
    check_success(register(paths, third_public))
    entry = paths["record"]
    before = read_record(paths)
    def remove_other_recipient():
        check_success(cli(paths, "recipients", "remove", entry, "--name", "second"))

    command = ("recipients", "add", entry, "--recipient", "third", "--identity", first)
    status, output = via_tty(paths, command, password, on_prompt=remove_other_recipient)
    assert status != 0 and b"record changed" in output
    assert SECRET.encode() not in output
    after = read_record(paths)
    assert after["payload"] == before["payload"]
    assert after["recipients"] == [
        row for row in before["recipients"] if row["name"] != "second"
    ]


@pytest.mark.parametrize("layout", ["inline", "named"])
def test_migration_preserves_payload_wrapped_keys_and_decryption(paths, layout):
    keys = [
        make_key(paths["directory"], "reader-ed25519"),
        make_key(paths["directory"], "reader-ecdsa", "ecdsa", 384),
        make_key(paths["directory"], "reader-rsa", "rsa", 2048),
    ]
    check_success(encrypt(paths, *(public for _, public in keys)))
    named = read_record(paths)
    by_name = {public.stem: public for _, public in keys}
    legacy = {**named, "recipients": []}
    for row in named["recipients"]:
        public = by_name[row["name"]]
        if layout == "named":
            legacy["recipients"].append({k: v for k, v in row.items() if k != "public_key"})
            continue
        legacy["recipients"].append({
            "public_key": b" ".join(public.read_bytes().split()[:2]).decode("ascii"),
            "header": {
                **row["header"],
                "kid": subprocess.check_output(["ssh-keygen", "-lf", public]).decode().split()[1],
            },
            "encrypted_key": row["encrypted_key"],
        })
    save_record(paths, legacy)
    entry = paths["record"]
    legacy_bytes = entry.read_bytes()
    migrate = ("recipients", "migrate", entry)
    check_failure(cli(paths, "recipients", "remove", entry, "--name", "reader-rsa"), b"Migrate")
    for private, _ in keys:
        assert check_success(decrypt(paths, "--identity", private)) == PLAINTEXT
    last_public = keys[-1][1]
    (paths["registry"] / last_public.name).unlink()
    check_failure(cli(paths, *migrate, "--dry-run"), b"No registered name")
    check_failure(cli(paths, *migrate), b"No registered name")
    assert entry.read_bytes() == legacy_bytes
    if layout == "named":
        _, wrong = make_key(paths["directory"], "wrong-key", "rsa", 2048)
        check_success(cli(paths, "recipients", "register", "--name", last_public.stem,
                          "--public-key", wrong))
        check_failure(cli(paths, *migrate, "--dry-run"), b"differs")
        check_failure(cli(paths, *migrate), b"differs")
        assert entry.read_bytes() == legacy_bytes
        (paths["registry"] / last_public.name).unlink()
    check_success(register(paths, last_public))
    check_success(cli(paths, *migrate, "--dry-run"))
    assert entry.read_bytes() == legacy_bytes
    check_success(cli(paths, *migrate))
    assert read_record(paths) == named
    migrated_bytes = entry.read_bytes()
    assert all(line == line.rstrip() for line in migrated_bytes.splitlines())
    check_success(cli(paths, *migrate))
    assert entry.read_bytes() == migrated_bytes
    # Runtime consumers only receive the encrypted file and the private key.
    shutil.rmtree(paths["registry"])
    for private, _ in keys:
        assert check_success(decrypt(paths, "--identity", private)) == PLAINTEXT
        assert decrypt_bytes(entry, identities=[private]) == PLAINTEXT


def test_validate_all_inline_keys_and_reject_mixed_layouts(paths):
    first, second = [make_key(paths["directory"], name) for name in ("alice", "bob")]
    check_success(encrypt(paths, first[1], second[1]))
    record = read_record(paths)
    entry = record["recipients"][1]
    entry["public_key"] = record["recipients"][0]["public_key"]
    save_record(paths, record)
    check_failure(decrypt(paths, "--identity", first[0]), b"canonical")
    entry["public_key"] = second[1].read_text().strip()  # Includes a comment.
    save_record(paths, record)
    check_failure(decrypt(paths, "--identity", first[0]), b"canonical")
    del entry["public_key"]
    save_record(paths, record)
    check_failure(decrypt(paths, "--identity", first[0]), b"Invalid recipient")


def test_command_substitution_checks_exit_status(paths):
    private, public = make_key(paths["directory"], "reader")
    wrong, _ = make_key(paths["directory"], "wrong")
    check_success(encrypt(paths, public))
    script = '''
        set +x
        token="$("$1" "$2" decrypt "$3" --field token --raw --identity "$4")" &&
          printf '[%s]' "$token"
    '''
    command = ["sh", "-c", script, "sh", sys.executable, paths["tool"], paths["record"]]
    result = subprocess.run([*command, private], capture_output=True, check=True)
    assert result.stdout == b"[" + SECRET.encode() + b"]"
    failure = subprocess.run([*command, wrong], capture_output=True)
    check_failure(failure)
