"""RFC 8291 single-record Web Push with VAPID, and an injectable offline transport."""

import base64
import json
import os
import tempfile
import time
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..storage import encode, stamp
from .inbox import Center


def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _decode(value):
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def _public(key):
    return key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def _vapid(root):
    path = root / "vapid.json"
    if path.is_symlink() or root.is_symlink():
        raise ValueError("Invalid push key path")
    if not path.exists():
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        data = {
            "public_key": _b64(_public(key)),
            "private_key": key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            ).decode(),
            "subject": "mailto:admin@localhost",
        }
        with tempfile.NamedTemporaryFile(dir=root, mode="w", encoding="utf-8") as tmp:
            tmp.write(encode(data))
            tmp.flush()
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                pass  # A concurrent request published its complete key first.
    path.chmod(0o600)
    data = json.loads(path.read_text())
    if "private_key" in data:
        key = serialization.load_pem_private_key(data["private_key"].encode(), password=None)
    elif "privateKey" in data:
        # Backward compatibility with v1 raw base64url P-256 scalar vapid.json.
        scalar = int.from_bytes(_decode(data["privateKey"]), "big")
        key = ec.derive_private_key(scalar, ec.SECP256R1())
        data = {
            "public_key": data.get("public_key") or data.get("publicKey") or _b64(_public(key)),
            "subject": data.get("subject") or "mailto:admin@localhost",
        }
    else:
        raise ValueError("Missing VAPID private key")
    if _b64(_public(key)) != data["public_key"]:
        raise ValueError("Mismatched VAPID keys")
    return data, key


def push_status(root):
    data, _ = _vapid(root)
    with Center(root).connect() as db:
        count = db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0]
    return {"public_key": data["public_key"], "subscriptions": count, "configured": True}


def _validate(endpoint, keys):
    url = urlsplit(endpoint)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.port not in (None, 443)
        or url.fragment
        or not url.path
        or any(c.isspace() for c in endpoint)
        or "\\" in endpoint
    ):
        raise ValueError("Expected an HTTPS push endpoint")
    try:
        point, auth = _decode(keys["p256dh"]), _decode(keys["auth"])
        if len(point) != 65 or len(auth) != 16:
            raise ValueError
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Invalid Web Push subscription keys") from exc


def subscribe(root, endpoint, keys):
    _validate(endpoint, keys)
    _vapid(root)
    with Center(root).connect(write=True) as db:
        db.execute(
            "INSERT OR REPLACE INTO subscriptions VALUES (?,?,?)",
            (endpoint, encode({k: keys[k] for k in ("auth", "p256dh")}), stamp()),
        )
    return push_status(root)


def unsubscribe(root, endpoint):
    with Center(root).connect(write=True) as db:
        db.execute("DELETE FROM subscriptions WHERE endpoint=?", (endpoint,))
    return push_status(root)


def _send(subscription, payload, vapid):
    url = urlsplit(subscription["endpoint"])
    host = url.hostname
    if host not in {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"} and not (
        host.endswith(".push.apple.com") or host.endswith(".notify.windows.com")
    ):
        raise ValueError("Unsupported push service")
    data, signing_key = vapid
    claims = {"aud": "https://" + host, "exp": int(time.time()) + 3600, "sub": data["subject"]}
    token = jwt.encode(claims, signing_key, algorithm="ES256")
    client = _decode(subscription["keys"]["p256dh"])
    key = ec.generate_private_key(ec.SECP256R1())
    public = _public(key)
    secret = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), client))
    auth = _decode(subscription["keys"]["auth"])
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\0" + client + public).derive(secret)
    salt = os.urandom(16)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(ikm)
    plaintext = encode(payload).encode()
    if len(plaintext) > 3993:
        raise ValueError("Push too large")
    body = salt + (4096).to_bytes(4, "big") + bytes([len(public)]) + public
    body += AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    response = httpx.post(
        subscription["endpoint"],
        content=body,
        headers={
            "Authorization": f"vapid t={token}, k={data['public_key']}",
            "TTL": "1800",
            "Content-Type": "application/octet-stream",
            "Content-Encoding": "aes128gcm",
        },
        timeout=5,
        follow_redirects=False,
        trust_env=False,
    )
    return response.status_code


def send_push(root, payload, *, sender=None):
    with Center(root).connect() as db:
        rows = db.execute("SELECT * FROM subscriptions").fetchall()
    if not rows:
        return {"status": "no_subscriptions", "delivered": 0, "failed": 0}
    delivered = 0
    for row in rows:
        try:
            subscription = {"endpoint": row["endpoint"], "keys": json.loads(row["keys"])}
            _validate(**subscription)
            status = (sender or _send)(subscription, payload, _vapid(root))
            if status in (404, 410):
                unsubscribe(root, row["endpoint"])
            elif 200 <= status < 300:
                delivered += 1
        except Exception:
            # Never expose a token-bearing endpoint or let push failure retry a durable report.
            continue
    return {
        "status": "delivered" if delivered else "error",
        "delivered": delivered,
        "failed": len(rows) - delivered,
    }


def send_test_push(root, sender=None):
    return send_push(root, {"title": "Hermes", "body": "测试推送已送达"}, sender=sender)
