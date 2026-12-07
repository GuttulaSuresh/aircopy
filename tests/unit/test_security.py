import time

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from aircopy.security import sensitive
from aircopy.security.crypto import CryptoError, SessionCipher, b64e, link_key, random_nonce, safety_number
from aircopy.security.identity import Identity
from aircopy.security.pairing import PairingError, PairingHost, build_pair_uri, make_proof, normalize_code, parse_pair_uri
from aircopy.security.trust import TrustStore


def _pair_of_ciphers():
    link = random_nonce()
    nc, ns = random_nonce(), random_nonce()
    return SessionCipher.derive(link, nc, ns, is_client=True), SessionCipher.derive(link, nc, ns, is_client=False)


def test_session_roundtrip_both_directions():
    c, s = _pair_of_ciphers()
    assert s.decrypt(c.encrypt(b"hello")) == b"hello"
    assert c.decrypt(s.encrypt(b"world")) == b"world"


def test_tamper_detected():
    c, s = _pair_of_ciphers()
    f = bytearray(c.encrypt(b"secret"))
    f[-1] ^= 1
    with pytest.raises(CryptoError):
        s.decrypt(bytes(f))


def test_replay_rejected():
    c, s = _pair_of_ciphers()
    f1 = c.encrypt(b"a")
    s.decrypt(f1)
    with pytest.raises(CryptoError):
        s.decrypt(f1)


def test_reflection_rejected():
    c, _ = _pair_of_ciphers()
    with pytest.raises(CryptoError):
        c.decrypt(c.encrypt(b"x"))  # own frame bounced back uses the other key


def test_wrong_session_nonces_fail():
    link = random_nonce()
    c = SessionCipher.derive(link, random_nonce(), random_nonce(), is_client=True)
    s = SessionCipher.derive(link, random_nonce(), random_nonce(), is_client=False)
    with pytest.raises(CryptoError):
        s.decrypt(c.encrypt(b"x"))


def test_link_key_symmetric():
    a, b = X25519PrivateKey.generate(), X25519PrivateKey.generate()
    from aircopy.security.crypto import public_key_bytes

    assert link_key(a, public_key_bytes(b.public_key()), "A", "B") == link_key(b, public_key_bytes(a.public_key()), "B", "A")


@pytest.fixture
def host(tmp_path):
    ident = Identity.load_or_create(tmp_path / "h", "host-1")
    return PairingHost(ident, TrustStore(tmp_path / "h" / "trusted.json"))


@pytest.fixture
def joiner(tmp_path):
    return Identity.load_or_create(tmp_path / "j", "join-1")


def _request(joiner, host, code):
    link = joiner.link_key_with(host.identity.device_id, host.identity.public_bytes)
    return {
        "device_id": joiner.device_id,
        "name": "Joiner",
        "public_key": b64e(joiner.public_bytes),
        "port": 47800,
        "proof": make_proof("joiner", link, code, joiner.device_id, host.identity.device_id, joiner.public_bytes, host.identity.public_bytes),
    }


def test_pairing_success(host, joiner):
    w = host.open_window()
    res = host.handle_request(_request(joiner, host, w.code.lower().replace("-", " ")), "10.0.0.5")
    assert "proof" in res
    dev = host.trust.get("join-1")
    assert dev and dev.host == "10.0.0.5" and dev.public_bytes == joiner.public_bytes
    assert host.window is None  # single use


def test_pairing_wrong_code_and_lockout(host, joiner):
    host.open_window()
    for _ in range(5):
        with pytest.raises(PairingError):
            host.handle_request(_request(joiner, host, "AAAA-AAAA"), "x")
    assert host.window is None
    assert host.trust.get("join-1") is None


def test_pairing_expired(host, joiner):
    w = host.open_window(ttl_s=0.01)
    time.sleep(0.02)
    with pytest.raises(PairingError):
        host.handle_request(_request(joiner, host, w.code), "x")


def test_pairing_closed(host, joiner):
    with pytest.raises(PairingError):
        host.handle_request(_request(joiner, host, "ABCD-EFGH"), "x")


def test_pair_uri_roundtrip(host):
    uri = build_pair_uri("id1", "My Laptop", "192.168.1.4", 47800, host.identity.public_bytes, "ABCD-EFGH")
    d = parse_pair_uri(uri)
    assert d["name"] == "My Laptop" and d["port"] == 47800 and d["public_key"] == host.identity.public_bytes
    with pytest.raises(PairingError):
        parse_pair_uri("https://example.com")


def test_code_normalization():
    assert normalize_code("abcd-efgh") == normalize_code("ABCDEFGH ") == "ABCDEFGH"


def test_safety_number_order_independent(host, joiner):
    a, b = host.identity.public_bytes, joiner.public_bytes
    assert safety_number(a, b) == safety_number(b, a) and len(safety_number(a, b)) == 6


def test_identity_persists(tmp_path):
    a = Identity.load_or_create(tmp_path, "x")
    b = Identity.load_or_create(tmp_path, "x")
    assert a.public_bytes == b.public_bytes


@pytest.mark.parametrize(
    "text,kind",
    [
        ("my card 4111 1111 1111 1111 thanks", "payment card number"),
        ("AKIA" + "IOSFODNN7EXAMPLE", "AWS access key"),
        ("password: hunter2hunter2", "password"),
        ("-----BEGIN OPENSSH " + "PRIVATE KEY-----\nabc", "private key"),
        ("ghp_" + "a" * 36, "GitHub token"),
    ],
)
def test_sensitive_detected(text, kind):
    assert kind in sensitive.detect(text)


def test_sensitive_negatives():
    assert sensitive.detect("Meeting at 3pm, room 1234 5678") == []
    assert sensitive.detect("order 1234 5678 9012 3456") == []  # fails Luhn
