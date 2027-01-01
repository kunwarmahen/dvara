"""A notice that reaches a browser with the home page closed: Web Push.

push.py sends a notice to a phone through ntfy: an app to install, a
server to run, a topic to type. A browser can do it with none of those.
The home page asks "may I show you notices?", the browser answers with
an address of its maker's push server and two keys, and whoever holds
them can wake that browser. This module keeps them and does the sending.

THE WORDS ARE SEALED BEFORE THEY LEAVE. A browser hears only through its
maker's server (Google's for Chrome, Mozilla's for Firefox, Apple's for
Safari), so every notice does pass through somebody else's computer. It
passes encrypted for that one browser (RFC 8291): the push server sees
when a notice came, its size and which browser it is for, never a word of
it. Nobody is signed up: a person turns it on, on each device, and a
house where nobody did sends nothing to anyone.

ONLY TO A BROWSER MAKER'S SERVER. The address comes from the page, so
from whoever is signed in there. Posting to any address handed over would
let a person in the house knock on anything this service can reach, so
only https addresses at the known push servers (``SERVERS``) are taken.

ONE DEVICE, ONE PERSON. A browser subscribes once however many people
sign in on it. The last to turn it on has it: the address is taken off
whoever had it before, so nobody reads the last person's notices.

A DEVICE THAT IS GONE IS FORGOTTEN. The push server answers 404 or 410
for a browser that was reset or said no; that one is dropped at once. Any
other failure is recorded for the notice, as a failed ntfy post is.

EXCEPT IN ITS FIRST SECONDS. Google's server answers 410 for a browser it
signed up a moment ago, then takes the same post two to four seconds
later (seen with Chrome, on one fresh browser in three). So a device is
tried a few times when it is turned on, and kept only once a first notice
was taken: after that, gone means gone.

THE SAME BUTTONS, THE SAME MARKS. Keep and No, and a routine's Yes and
No, are made by push.py: each carries a mark good for that one answer.
The page's worker presses them (``POST /push/answer``).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from dvara.push import WITHIN, Pusher

#: The channel's kind, in notices.
KIND = "web-push"
KEY_FILE = "webpush.key"
DEVICES_FILE = "webpush.json"
#: The push servers of the browsers there are: the host, or what it ends in.
SERVERS = ("fcm.googleapis.com", ".push.services.mozilla.com", ".push.apple.com",
           ".notify.windows.com")
#: Devices kept for one person; the oldest goes when there are more.
DEVICES = 10
#: How long a push server holds a notice for a browser that is off: a day.
#: Later than that, the notices on the page say it better.
HOLD = 24 * 3600
#: Seconds between tries of a new device's first notice.
TRIES = (1.0, 2.0, 3.0)
#: The most bytes of words in one notice. A push server takes 4096 in all.
WORDS = 2000
#: Who is sending, which a push server wants to be told. A made-up address:
#: the owner's own is nobody's business.
SENDER = "mailto:dvara@example.com"


class NotADevice(ValueError):
    """What the page handed over isn't a browser's subscription."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _raw(text: object) -> bytes:
    text = str(text or "")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        return b""


def _point(public) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def _hkdf(salt: bytes, secret: bytes, info: bytes, length: int) -> bytes:
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(SHA256(), length, salt, info).derive(secret)


def seal(words: bytes, browser: bytes, auth: bytes, *, ours=None,
         salt: bytes | None = None) -> bytes:
    """``words`` encrypted for one browser (RFC 8291, aes128gcm). ``ours``
    and ``salt`` are fresh each time; a test gives the RFC's own."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    theirs = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), browser)
    ours = ours or ec.generate_private_key(ec.SECP256R1())
    salt = salt or secrets.token_bytes(16)
    mine = _point(ours.public_key())
    shared = _hkdf(auth, ours.exchange(ec.ECDH(), theirs),
                   b"WebPush: info\0" + browser + mine, 32)
    key = _hkdf(salt, shared, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _hkdf(salt, shared, b"Content-Encoding: nonce\0", 12)
    head = salt + (4096).to_bytes(4, "big") + bytes([len(mine)]) + mine
    return head + AESGCM(key).encrypt(nonce, words + b"\x02", None)


def device(given: object) -> dict[str, str]:
    """A browser's subscription, checked: where to post, and its two keys."""
    from cryptography.hazmat.primitives.asymmetric import ec

    given = given if isinstance(given, dict) else {}
    keys = given.get("keys") if isinstance(given.get("keys"), dict) else {}
    endpoint = str(given.get("endpoint") or "")
    try:
        place = urlsplit(endpoint)
        host, port = (place.hostname or "").lower(), place.port
    except ValueError:
        raise NotADevice("that isn't a push server's address") from None
    known = any(host.endswith(s) if s.startswith(".") else host == s for s in SERVERS)
    if place.scheme != "https" or port not in (None, 443) or place.username \
            or not known or len(endpoint) > 2000:
        raise NotADevice(f"{host or 'that'} isn't a browser's push server Dvara knows")
    browser, auth = _raw(keys.get("p256dh")), _raw(keys.get("auth"))
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), browser)
    except ValueError:
        raise NotADevice("the browser's key can't be read") from None
    if len(auth) != 16:
        raise NotADevice("the browser's key can't be read")
    return {"endpoint": endpoint, "p256dh": _b64(browser), "auth": _b64(auth)}


class Gone(Exception):
    """The push server has no such browser (any more, or yet)."""


class WebPush:
    """The browsers that asked for notices, and posting to them."""

    def __init__(self, state: Path) -> None:
        self.state = state
        self._lock = threading.Lock()
        # push.py draws the buttons. It wants a home page to press to; the
        # page's own worker knows where it is, so the address isn't used.
        self._drawn = Pusher("", state, click="http://house")

    # ---- the key a push server knows this house by -------------------------

    def _private(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            NoEncryption,
            PrivateFormat,
            load_pem_private_key,
        )
        path = self.state / KEY_FILE
        with self._lock:
            # a key there but unreadable is an error, never a new one:
            # every browser subscribed to the old key
            if path.exists():
                return load_pem_private_key(path.read_bytes(), None)
            key = ec.generate_private_key(ec.SECP256R1())
            self._write(path, key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8,
                                                NoEncryption()))
            return key

    def key(self) -> str:
        """The public half, which a browser subscribes with."""
        return _b64(_point(self._private().public_key()))

    def _pass(self, endpoint: str) -> str:
        """The signed line that says who is posting (VAPID, RFC 8292)."""
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        from cryptography.hazmat.primitives.hashes import SHA256

        private, place = self._private(), urlsplit(endpoint)
        said = ".".join(_b64(json.dumps(part).encode()) for part in (
            {"typ": "JWT", "alg": "ES256"},
            {"aud": f"{place.scheme}://{place.netloc}", "exp": int(time.time()) + 12 * 3600,
             "sub": SENDER}))
        r, s = decode_dss_signature(private.sign(said.encode(), ec.ECDSA(SHA256())))
        signed = _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        return f"vapid t={said}.{signed}, k={_b64(_point(private.public_key()))}"

    # ---- who asked for notices, and where ----------------------------------

    @staticmethod
    def _write(path: Path, raw: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        with os.fdopen(fd, "wb") as out:      # mkstemp makes it the owner's alone
            out.write(raw)
        os.replace(name, path)

    def _read(self) -> dict[str, list[dict]]:
        try:
            kept = json.loads((self.state / DEVICES_FILE).read_text())
        except FileNotFoundError:
            return {}
        except ValueError:      # a broken list: each device turns it on again
            return {}
        return kept if isinstance(kept, dict) else {}

    def _drop(self, kept: dict[str, list[dict]], endpoint: str) -> None:
        for who in list(kept):
            kept[who] = [d for d in kept[who] if d["endpoint"] != endpoint]
            if not kept[who]:
                del kept[who]

    def _save(self, kept: dict[str, list[dict]]) -> None:
        self._write(self.state / DEVICES_FILE, json.dumps(kept, indent=1).encode())

    def devices(self, actor: str) -> list[dict]:
        with self._lock:
            return self._read().get(actor, [])

    def marks(self, actor: str) -> list[str]:
        """Each device by a hash of its address: enough for a browser to
        find itself in the list, and nothing another could post to."""
        return [hashlib.sha256(d["endpoint"].encode()).hexdigest()[:16]
                for d in self.devices(actor)]

    async def turn_on(self, actor: str, given: object, name: str = "") -> None:
        """A device kept once a first notice reached its push server, so the
        person sees it work. Raises what stopped it, and keeps nothing."""
        one = device(given)
        for wait in (*TRIES, None):
            try:
                await asyncio.to_thread(self.post, one, {
                    "text": "Notices will arrive here.", "quiet": False, "buttons": []})
                break
            except Gone:
                if wait is None:
                    raise
                await asyncio.sleep(wait)
        self.add(actor, given, name)

    def add(self, actor: str, given: object, name: str = "") -> dict:
        one = {**device(given), "name": name[:80],
               "at": datetime.now(UTC).isoformat(timespec="seconds")}
        with self._lock:
            kept = self._read()
            self._drop(kept, one["endpoint"])
            kept[actor] = [*kept.get(actor, []), one][-DEVICES:]
            self._save(kept)
        return one

    def forget(self, actor: str, endpoint: str | None = None) -> int:
        """One of this person's devices, or all of them; how many went."""
        with self._lock:
            kept = self._read()
            had = kept.get(actor, [])
            left = [d for d in had if endpoint and d["endpoint"] != endpoint]
            if len(left) == len(had):
                return 0
            kept[actor] = left
            if not left:
                del kept[actor]
            self._save(kept)
        return len(had) - len(left)

    # ---- sending -----------------------------------------------------------

    def drawn(self, actor: str, text: str, file: Path | None = None,
              extra: dict | None = None) -> list[dict]:
        """A notice as the worker shows it: one for each fact a look back
        noticed, otherwise one in all; with push.py's buttons."""
        extra = extra or {}
        made: list[tuple[str, list[dict]]] = []
        if file is not None:
            text = f"{text}\n(a file came with it: {file.name})"
        elif not extra.get("offer"):
            made = self._drawn.remember_posts(actor, extra.get("remember"))
        if not made:
            buttons = self._drawn.actions(actor, extra.get("offer"))
            if not buttons and extra.get("taps"):
                buttons = self._drawn.tap_actions(actor, extra["taps"])
            made = [(text, buttons)]
        return [{"text": said.encode()[:WORDS].decode(errors="ignore"), "quiet": n > 0,
                 "buttons": [{"label": b["label"], "press": json.loads(b["body"])}
                             for b in buttons]}
                for n, (said, buttons) in enumerate(made)]

    async def notice(self, address: str, text: str, file: Path | None = None,
                     extra: dict | None = None) -> None:
        """``address`` is the person. Sent when one of their browsers took
        it; an error only when every one of them failed."""
        posts = self.drawn(address, text, file, extra)
        reached, problem = 0, None
        for one in self.devices(address):
            try:
                for post in posts:
                    await asyncio.to_thread(self.post, one, post)
                reached += 1
            except Gone as exc:
                problem = problem or exc
                with self._lock:
                    kept = self._read()
                    self._drop(kept, one["endpoint"])
                    self._save(kept)
            except Exception as exc:     # one device's trouble is its own
                problem = exc
        if problem is not None and not reached:
            raise problem

    def post(self, one: dict, shown: dict) -> None:
        """One notice to one browser; ``Gone`` when its push server has no
        such browser."""
        sealed = seal(json.dumps(shown, ensure_ascii=False).encode(),
                      _raw(one["p256dh"]), _raw(one["auth"]))
        request = urllib.request.Request(one["endpoint"], data=sealed, method="POST", headers={
            "Authorization": self._pass(one["endpoint"]), "TTL": str(HOLD),
            "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
            "Urgency": "low" if shown.get("quiet") else "high"})
        try:
            with urllib.request.urlopen(request, timeout=WITHIN) as answer:
                answer.read()
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code in (404, 410):
                    raise Gone("the push server doesn't know that browser") from None
                raise RuntimeError(f"the push server answered {exc.code}") from None
