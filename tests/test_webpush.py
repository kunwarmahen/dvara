"""Notices in a browser with the page closed (webpush.py).

The bias these tests encode: WORDS READ BY THE WRONG ONE. A notice
passes through a browser maker's server, so it must be sealed for one
browser (checked against the RFC's own worked example, not against
itself); a browser two people use must carry only the last one's; and
an address handed over by a page must never make this service post to
something that isn't a push server.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import urllib.error

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("cryptography")

from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402
from cryptography.hazmat.primitives.hashes import SHA256  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from dvara import webpush  # noqa: E402
from dvara.actors import ActorBook  # noqa: E402
from dvara.http import create_app  # noqa: E402
from dvara.webpush import KIND, NotADevice, WebPush, _b64, _hkdf, _point, _raw  # noqa: E402

TOKEN = "a-token-long-enough-to-be-real"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
FCM = "https://fcm.googleapis.com/fcm/send/"


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("YANTRA_USER", "the-machine")


class Browser:
    """A browser's half: its subscription, and reading what was sealed."""

    def __init__(self, name: str) -> None:
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"sixteen bytes!!!"
        self.sub = {"endpoint": FCM + name, "keys": {
            "p256dh": _b64(_point(self.private.public_key())), "auth": _b64(self.auth)}}

    def read(self, sealed: bytes) -> dict:
        salt, mine, box = sealed[:16], sealed[21:86], sealed[86:]
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), mine)
        shared = _hkdf(self.auth, self.private.exchange(ec.ECDH(), public),
                       b"WebPush: info\0" + _point(self.private.public_key()) + mine, 32)
        key = _hkdf(salt, shared, b"Content-Encoding: aes128gcm\0", 16)
        nonce = _hkdf(salt, shared, b"Content-Encoding: nonce\0", 12)
        words = AESGCM(key).decrypt(nonce, box, None)
        assert words.endswith(b"\x02")
        return json.loads(words[:-1])


@pytest.fixture
def sent(monkeypatch):
    """Every post, kept instead of sent; ``sent.answers[endpoint]`` is a
    status for the push server to refuse with."""
    class Sent(list):
        answers: dict = {}
    posts = Sent()
    posts.answers = {}

    def urlopen(request, timeout=None):
        posts.append(request)
        code = posts.answers.get(request.full_url)
        if isinstance(code, list):
            code = code.pop(0) if code else None
        if code:
            raise urllib.error.HTTPError(request.full_url, code, "no", {}, io.BytesIO(b""))
        return io.BytesIO(b"")
    monkeypatch.setattr(webpush.urllib.request, "urlopen", urlopen)
    return posts


def two() -> ActorBook:
    return ActorBook.from_dict({"actor": {"owner": {"agents": ["greeter"]},
                                          "ravi": {"agents": ["greeter"]}}})


def test_sealed_as_the_rfc_works_it_out():
    """RFC 8291, appendix A."""
    ours = ec.derive_private_key(
        int.from_bytes(_raw("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
        ec.SECP256R1())
    sealed = webpush.seal(
        b"When I grow up, I want to be a watermelon",
        _raw("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpk"
             "NtoIAiw4"),
        _raw("BTBZMqHH6r4Tts7J_aSIgg"), ours=ours, salt=_raw("DGv6ra1nlYgDCS1FRnbzlw"))
    assert _b64(sealed) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocIn"
        "mYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNW"
        "QexSgSxsj_Qulcy4a-fN")


@pytest.mark.parametrize("endpoint", [
    "http://fcm.googleapis.com/x", "https://127.0.0.1/x", "https://192.168.1.1:8123/x",
    "https://fcm.googleapis.com.evil.example/x", "https://evilpush.apple.com/x",
    "https://fcm.googleapis.com@10.0.0.1/x", "https://fcm.googleapis.com:8443/x",
    "file:///etc/passwd", "https://[/x", ""])
def test_only_a_browser_makers_server_is_posted_to(endpoint):
    with pytest.raises(NotADevice):
        webpush.device({**Browser("x").sub, "endpoint": endpoint})


def test_keys_that_are_not_keys_are_refused():
    good = Browser("x").sub
    for keys in (None, {}, {**good["keys"], "p256dh": "AAAA"}, {**good["keys"], "auth": "AAAA"}):
        with pytest.raises(NotADevice):
            webpush.device({**good, "keys": keys})


def test_the_house_signs_who_is_posting_and_never_names_the_owner(tmp_path):
    there = WebPush(tmp_path)
    line = there._pass(FCM + "one")
    token, key = line.removeprefix("vapid t=").split(", k=")
    assert key == there.key() == WebPush(tmp_path).key()      # kept over a restart
    said, _, signed = token.rpartition(".")
    raw = _raw(signed)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _raw(key))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"),
                                       int.from_bytes(raw[32:], "big")),
                  said.encode(), ec.ECDSA(SHA256()))
    claims = json.loads(base64.urlsafe_b64decode(said.split(".")[1] + "=="))
    assert claims["aud"] == "https://fcm.googleapis.com"
    assert claims["sub"] == "mailto:dvara@example.com"
    assert (tmp_path / webpush.KEY_FILE).stat().st_mode & 0o077 == 0


def test_an_unreadable_key_is_never_replaced(tmp_path):
    (tmp_path / webpush.KEY_FILE).write_text("torn")
    with pytest.raises(ValueError):
        WebPush(tmp_path).key()
    assert (tmp_path / webpush.KEY_FILE).read_text() == "torn"


def test_turned_on_from_the_page_then_a_notice_arrives_sealed(make_service, sent):
    service, laptop = make_service(actors=two(), web=True), Browser("laptop")
    with TestClient(create_app(service, token=TOKEN)) as client:
        before = client.get("/web/push?actor=owner", headers=AUTH).json()
        assert before["topic"] is None and before["devices"] == []
        assert len(_raw(before["key"])) == 65
        # nobody asked for notices here: nothing tries to go there
        assert KIND not in client.post("/notify", headers=AUTH, json={
            "actor": "owner", "text": "hello"}).json()["sent"]
        assert not sent

        on = client.post("/web/push/device", headers=AUTH, json={
            "actor": "owner", "subscription": laptop.sub, "name": "Chrome"})
        mine = hashlib.sha256(laptop.sub["endpoint"].encode()).hexdigest()[:16]
        assert on.json() == {"devices": [mine]}     # the browser finds itself by it
        assert laptop.read(sent[-1].data)["text"] == "Notices will arrive here."

        got = client.post("/notify", headers=AUTH, json={
            "actor": "owner", "text": "The gate is open"}).json()
        assert KIND in got["sent"]
        assert b"gate" not in sent[-1].data
        assert laptop.read(sent[-1].data) == {"text": "The gate is open", "quiet": False,
                                              "buttons": []}
        count = len(sent)
        client.post("/notify", headers=AUTH, json={"actor": "ravi", "text": "for Ravi"})
        assert len(sent) == count                             # not on the owner's browser

        off = client.post("/web/push/forget", headers=AUTH, json={
            "actor": "owner", "endpoint": laptop.sub["endpoint"]})
        assert off.json() == {"gone": 1}
        assert service.webpush.devices("owner") == []


def test_every_route_needs_the_key_and_a_real_person(make_service, sent):
    service = make_service(actors=two(), web=True)
    body = {"actor": "owner", "subscription": Browser("x").sub}
    with TestClient(create_app(service, token=TOKEN)) as client:
        for path in ("/web/push/device", "/web/push/forget"):
            assert client.post(path, json=body).status_code == 401
        post = lambda b: client.post("/web/push/device", headers=AUTH, json=b)  # noqa: E731
        assert post({**body, "actor": "nobody"}).status_code == 404
        assert post({**body, "subscription": {"endpoint": "https://10.0.0.1/"}}).status_code \
            == 400
    assert not sent


def test_a_new_browser_google_does_not_know_yet_is_tried_again(tmp_path, sent, monkeypatch):
    # Google answers 410 for the first seconds after Chrome signed up
    monkeypatch.setattr(webpush, "TRIES", (0, 0, 0))
    there, one = WebPush(tmp_path), Browser("x")
    sent.answers = {one.sub["endpoint"]: [410, 410]}
    asyncio.run(there.turn_on("owner", one.sub))
    assert len(sent) == 3 and len(there.devices("owner")) == 1


def test_a_device_whose_first_notice_fails_is_not_kept(make_service, sent, monkeypatch):
    monkeypatch.setattr(webpush, "TRIES", (0,))
    service, one = make_service(actors=two(), web=True), Browser("x")
    with TestClient(create_app(service, token=TOKEN)) as client:
        for code in (403, 410):
            sent.answers = {one.sub["endpoint"]: code}
            assert client.post("/web/push/device", headers=AUTH, json={
                "actor": "owner", "subscription": one.sub}).status_code == 502
            assert service.webpush.devices("owner") == []


def test_one_browser_carries_only_the_last_persons_notices(tmp_path):
    there, shared = WebPush(tmp_path), Browser("shared")
    there.add("owner", shared.sub)
    there.add("ravi", shared.sub)
    assert there.devices("owner") == [] and len(there.devices("ravi")) == 1
    assert (tmp_path / webpush.DEVICES_FILE).stat().st_mode & 0o077 == 0
    assert there.forget("owner", shared.sub["endpoint"]) == 0     # not theirs to take off
    for n in range(webpush.DEVICES + 3):
        there.add("ravi", Browser(f"b{n}").sub)
    assert len(there.devices("ravi")) == webpush.DEVICES
    assert there.forget("ravi") == webpush.DEVICES and there.devices("ravi") == []


def test_a_browser_that_is_gone_is_forgotten_and_the_others_still_hear(tmp_path, sent):
    there, gone, here = WebPush(tmp_path), Browser("gone"), Browser("here")
    there.add("owner", gone.sub)
    there.add("owner", here.sub)
    sent.answers = {gone.sub["endpoint"]: 410}
    asyncio.run(there.notice("owner", "hi"))
    assert [d["endpoint"] for d in there.devices("owner")] == [here.sub["endpoint"]]
    assert here.read(sent[-1].data)["text"] == "hi"
    # the last one gone: the notice isn't called sent
    there.add("ravi", gone.sub)
    with pytest.raises(webpush.Gone):
        asyncio.run(there.notice("ravi", "hi"))
    assert there.devices("ravi") == []
    # a push server in trouble: said, and the device kept for next time
    sent.answers = {here.sub["endpoint"]: 500}
    with pytest.raises(RuntimeError, match="500"):
        asyncio.run(there.notice("owner", "hi"))
    assert len(there.devices("owner")) == 1


def test_long_words_are_cut_to_what_a_push_server_takes(tmp_path, sent):
    there, one = WebPush(tmp_path), Browser("x")
    there.add("owner", one.sub)
    asyncio.run(there.notice("owner", "नमस्ते " * 2000, extra={"taps": [
        {"label": "Yes", "word": "/routines yes abcd"},
        {"label": "No", "word": "/routines no abcd"}]}))
    assert len(sent[-1].data) <= 4096
    assert one.read(sent[-1].data)["text"].startswith("नमस्ते")


def test_buttons_carry_marks_dvara_takes_without_ntfy(make_service, sent):
    """A skill offered, kept from the notification: the press the worker
    sends is taken with no ntfy server in the house, and only as made."""
    service, one = make_service(actors=two(), web=True), Browser("x")
    service.webpush.add("owner", one.sub)
    asyncio.run(service.webpush.notice("owner", "Keep this skill?", extra={
        "offer": {"agent": "greeter", "id": "4638"}}))
    keep, drop = one.read(sent[-1].data)["buttons"]
    assert (keep["label"], drop["label"]) == ("Keep", "Not now")
    with TestClient(create_app(service, token=TOKEN)) as client:
        press = {**keep["press"], "via": "page"}
        assert client.post("/push/answer", headers=AUTH,
                           json={**press, "word": "drop"}).status_code == 403
        assert client.post("/push/answer", headers=AUTH, json=press).status_code == 200
        lines = client.get("/web?actor=owner", headers=AUTH).json()["lines"]
        assert lines[0]["text"] == "/skills keep 4638"


def test_each_fact_noticed_is_its_own_with_one_sound(tmp_path):
    shown = WebPush(tmp_path).drawn("owner", "greeter noticed …", extra={"remember": {
        "agent": "greeter", "items": ["Lives in Pune", "Has a cat"]}})
    assert [(s["quiet"], [b["label"] for b in s["buttons"]]) for s in shown] == [
        (False, ["Keep", "No", "Keep all"]), (True, ["Keep", "No", "Keep all"])]
