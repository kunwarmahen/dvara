"""The HTTP surface -- a transport, and honest about being only that.

Ten endpoints for any caller, a dozen more for a page's chat (web.py),
no session state, no cleverness. Everything that decides
anything lives in ``service.py``; this module moves JSON.

THREE WAYS IN, AND THEY ARE NOT THE SAME WAY. ``/message`` starts a turn;
``/asks`` and ``/asks/{id}`` release one that is already standing there
waiting for a person to approve a tool call. They have to be separate
paths, because a turn holds its conversation's lock while it waits -- an
approval arriving as a MESSAGE would queue up behind the very turn it was
meant to release, and sit there until the deadline passed. ``/holds`` and
``/holds/{id}`` carry on a turn that stopped because nobody answered in
time (notes/16): nothing is standing there any more, so an answer there
STARTS the rest of the turn and replies with what it came to.

A FOURTH WAY IN, FOR A TURN THAT IS NOT DVARA'S. ``/ask`` puts one
question to a person and replies with their answer -- for a run started
somewhere else (Samay's direct road) that met a call nobody allowed
ahead of time. The question is the same question a turn here would put,
on the same desk, through the same owner's rules; only the turn lives
elsewhere. ``/phone/ready`` is the check before such a run that works
the phone: in use, locked (its person asked to unlock it), asleep (woken),
exactly as a phone schedule here is checked. ``/call`` runs one tool as a
person with no model -- a watch's look, with their own accounts --
``/reading`` says what one of Prahari's shared readings was last,
and ``/mail-login`` hands the mailbox Prahari keeps open for them their
mail login, from their own Setu folder.

THE TOKEN AUTHENTICATES THE CALLER, NOT THE PERSON. That distinction is
the whole security posture of this layer. A caller here is a channel
adapter -- a Telegram bridge, a script, the owner's own terminal --
running inside the owner's trust boundary. So the body's ``actor`` field
is an ASSERTION BY A TRUSTED CALLER, which is exactly why the bearer
token guarding it is mandatory rather than optional: without it, anyone
who can reach the port can claim to be anyone in the actors file.

TWO WAYS TO SAY WHO, AND AN ADAPTER SHOULD PREFER THE SECOND. ``actor``
is that assertion. ``channel`` -- ``{"kind": "telegram", "id": "8675309"}``
-- hands over the identity the adapter actually has and lets the roster
map it, which is the same trust boundary with one fewer place to be
wrong: a bridge that carries no table of its own cannot carry a stale
one, and an owner who removes somebody from ``actors.toml`` has removed
them, rather than having removed them from one of two files. Both forms
are accepted on every endpoint that names a person; exactly one per
request.

Consequences, accepted on purpose:

* Bind to localhost by default. A service reachable from the network is a
  decision an owner makes explicitly, with a reverse proxy and TLS in
  front of it, not something that happens because a default was 0.0.0.0.
* No token, no app. ``create_app`` refuses to build rather than start
  something that would serve a stranger, because "I will add auth later"
  is how it never gets added.
* Comparison is constant-time. A token compared with ``==`` leaks its
  length and its prefix to anyone patient.

ONE PROCESS MAY DO BOTH JOBS. ``create_app(..., alongside=...)`` starts a
coroutine on the server's own event loop and cancels it on shutdown --
which is how ``dvara serve --telegram`` runs a bot and an HTTP surface
together. It is not a convenience: two processes over one state directory
is refused (``claim.py``), because the per-session lock and the queue of
pending questions live in memory, so this is the only way to have both.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from yantra import parse_grant

from dvara.actors import PHONE_NAME, Channel
from dvara import remembering
from dvara.asks import NotYours
from dvara.errors import ConfigProblem, Refused
from dvara.holds import NoSuchHold, NotYourHold
from dvara.service import Service


#: Buttons a notice may carry, at most, and how long a word may be.
TAPS_AT_MOST, TAP_WORD = 3, 60


def _taps(raw) -> list[dict]:
    """A notice's buttons, checked: slash words only, short, three at most."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > TAPS_AT_MOST:
        raise HTTPException(status_code=400, detail=f"taps is a list of at most "
                                                    f"{TAPS_AT_MOST} {{word, label}}")
    out = []
    for tap in raw:
        word = str((tap or {}).get("word") or "").strip() if isinstance(tap, dict) else ""
        label = str((tap or {}).get("label") or "").strip() if isinstance(tap, dict) else ""
        if not word.startswith("/") or len(word) > TAP_WORD or "\n" in word or not label:
            raise HTTPException(status_code=400, detail=(
                "each tap is {word, label}, its word a slash word (/routines yes K7Q2MX)"))
        out.append({"word": word, "label": label[:24]})
    return out


def _whom(body: dict) -> tuple[str | None, Channel | None]:
    """Read who a request is about, in whichever of the two forms it used.

    Rejected here rather than in the service for the ones that are a
    MALFORMED REQUEST rather than a refused one: a ``channel`` that is
    not an object with two strings in it is a caller with a bug, and 400
    says so where a polite sentence in a reply body would be read by a
    bridge as the agent having answered something.
    """
    actor, channel = body.get("actor"), body.get("channel")
    if actor is not None and channel is not None:
        raise HTTPException(
            status_code=400,
            detail="name a person with actor or with channel, not both")
    if channel is not None:
        if not isinstance(channel, dict):
            raise HTTPException(
                status_code=400,
                detail='channel must be {"kind": ..., "id": ...}')
        kind, native = channel.get("kind"), channel.get("id")
        if not isinstance(kind, str) or not kind.strip():
            raise HTTPException(status_code=400,
                                detail="missing or empty: channel.kind")
        # Numbers allowed for the same reason actors.toml allows them:
        # a Telegram id is a number everywhere Telegram writes one down,
        # and JSON is one more place an adapter would have to remember to
        # quote it.
        if isinstance(native, bool) or not isinstance(native, str | int):
            raise HTTPException(status_code=400,
                                detail="missing or empty: channel.id")
        if not str(native).strip():
            raise HTTPException(status_code=400,
                                detail="missing or empty: channel.id")
        return None, Channel(kind=kind, id=str(native))
    if not isinstance(actor, str) or not actor.strip():
        raise HTTPException(
            status_code=400,
            detail="missing or empty: actor (or a channel naming one)")
    return actor, None


def _resolve(service: Service, kind: str | None, native: str | None) -> str:
    """A channel identity, as an actor id, for the two ask endpoints.

    404 for an unmapped identity, not 403: the caller is inside the
    owner's trust boundary and what it has is a name for nobody. The
    sentence stays the roster's own, which says nothing about who else
    exists.
    """
    if not kind or not native:
        raise HTTPException(
            status_code=400,
            detail="channel and channel_id go together; neither is enough "
                   "on its own")
    try:
        return service.actors.resolve(kind, native).id
    except Refused as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


def _attachments(files) -> list:
    """``files: [{"name", "data"}]``, data in base64, as the page sends a
    file it was given (attached.py keeps them)."""
    import base64
    import binascii

    from dvara.attached import Attachment

    if files is None:
        return []
    if not isinstance(files, list):
        raise ValueError("files must be a list of {name, data}")
    out = []
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) \
                or not isinstance(f.get("data"), str):
            raise ValueError("each file needs a name and its data (base64)")
        try:
            out.append(Attachment(f["name"], base64.b64decode(f["data"], validate=True)))
        except (binascii.Error, ValueError):
            raise ValueError(f"{f['name']}: its data isn't base64") from None
    return out


def create_app(service: Service, *, token: str,
               alongside: Callable[[], Awaitable[None]] | None = None) -> Any:
    """A FastAPI app in front of one ``Service``.

    FastAPI is imported at MODULE level rather than in here, which looks
    like a stylistic choice and is not: this file carries ``from
    __future__ import annotations``, so FastAPI resolves every parameter
    annotation against the module's globals. A ``Request`` imported
    inside the function is invisible there, and FastAPI silently decides
    the parameter must be a body field -- every request then 422s before
    a line of this code runs. The optional dependency stays optional
    because nothing imports ``dvara.http`` until somebody serves.
    """
    if not token or len(token) < 16:
        raise ConfigProblem(
            "dvara needs a bearer token of at least 16 characters "
            "($DVARA_TOKEN); a service without one serves whoever "
            "reaches the port"
        )

    @asynccontextmanager
    async def lifespan(_app):
        # ``alongside`` is how a channel adapter runs IN THIS PROCESS
        # rather than beside it -- a Telegram long poll, today. It goes on
        # the server's own loop on purpose: one process means one ask
        # desk and one set of per-session locks, which is the whole of
        # why two of these may not share a state directory (claim.py).
        job = (asyncio.ensure_future(alongside())
               if alongside is not None else None)
        # What happens with nobody writing: a look back over a quiet
        # conversation, a daily check of every sign-in (Service.chores).
        chores = asyncio.ensure_future(service.chores())
        try:
            yield
        finally:
            chores.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await chores
            # Sockets back on the way out. A lifespan rather than the
            # on_event decorator: the older hook is deprecated, and a
            # DeprecationWarning in a service is a warning nobody sees.
            if job is not None:
                job.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await job
            await service.aclose()

    app = FastAPI(title="dvara", docs_url=None, redoc_url=None,
                  lifespan=lifespan)

    def check(authorization: str | None) -> None:
        offered = ""
        if authorization and authorization.lower().startswith("bearer "):
            offered = authorization[7:]
        if not secrets.compare_digest(offered, token):
            raise HTTPException(status_code=401, detail="unauthorized")

    @app.get("/health")
    async def health(authorization: str | None = Header(default=None)) -> dict:
        check(authorization)
        return {"ok": True, "agents": len(service.roster.names()),
                "actors": len(service.actors)}

    @app.get("/agents")
    async def agents(authorization: str | None = Header(default=None)) -> dict:
        """What this service can offer. A listing loads no package's code."""
        check(authorization)
        return {"agents": service.roster.names()}

    @app.post("/message")
    async def message(request: Request,
                      authorization: str | None = Header(default=None)) -> dict:
        check(authorization)
        body = await request.json()
        missing = [f for f in ("agent", "thread", "text")
                   if not isinstance(body.get(f), str) or not body[f].strip()]
        if missing:
            raise HTTPException(status_code=400,
                                detail=f"missing or empty: {', '.join(missing)}")
        actor, via = _whom(body)
        unattended = body.get("unattended", False)
        allow_tools = body.get("allow_tools") or []
        if not isinstance(unattended, bool):
            raise HTTPException(status_code=400,
                                detail="unattended is true or false")
        if not isinstance(allow_tools, list) or not all(
                isinstance(g, str) for g in allow_tools):
            raise HTTPException(status_code=400,
                                detail="allow_tools is a list of tool-name globs")
        for text in allow_tools:
            try:
                parse_grant(text)
            except ValueError as exc:
                raise HTTPException(status_code=400,
                                    detail=f"allow_tools: {exc}") from None
        if allow_tools and not unattended:
            # An answer given ahead of time is for a turn nobody is at.
            # A person who IS there answers the question when it comes.
            raise HTTPException(status_code=400,
                                detail="allow_tools goes with unattended: true")
        # A schedule's own: the phone, the steps its person let it do on it
        # unasked, and how long its questions may wait (service.deliver).
        phone = body.get("phone", False)
        phone_steps = body.get("phone_steps") or []
        wait = body.get("wait")
        if not isinstance(phone, bool) and not (
                isinstance(phone, str) and PHONE_NAME.match(phone)):
            raise HTTPException(status_code=400,
                                detail="phone is true, false, or one phone's name")
        if not isinstance(phone_steps, list) or not all(
                isinstance(s, str) for s in phone_steps):
            raise HTTPException(status_code=400,
                                detail="phone_steps is a list of sentences")
        if wait is not None and (isinstance(wait, bool)
                                 or not isinstance(wait, (int, float)) or wait <= 0):
            raise HTTPException(status_code=400, detail="wait is seconds, more than 0")
        if (phone or phone_steps or wait is not None) and not unattended:
            raise HTTPException(status_code=400,
                                detail="phone, phone_steps and wait go with unattended: true")
        if phone_steps and not phone:
            raise HTTPException(status_code=400, detail="phone_steps go with phone: true")
        # Which way the turn came in, for the page (runs.py): the caller's
        # own word (Samay says "samay"), else its channel's kind, else http.
        came_by = body.get("came_by")
        if came_by is not None and (not isinstance(came_by, str)
                                    or not re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", came_by)):
            raise HTTPException(status_code=400,
                                detail="came_by is one short lowercase word, like samay")
        came_by = came_by or (via.kind if via is not None else "http")
        # what the caller calls this turn (a schedule, a watch, a puck), for
        # the phone's log; a label for the person, never a key
        label = body.get("label") or ""
        if not isinstance(label, str):
            raise HTTPException(status_code=400, detail="label is a few words")
        stream = body.get("stream", False)
        if not isinstance(stream, bool):
            raise HTTPException(status_code=400, detail="stream is true or false")
        # Carry on the job a restart stopped in this thread (carrying.py),
        # from its last step; ``text`` is then only what it was asked.
        carry_on = body.get("carry_on", False)
        if not isinstance(carry_on, bool):
            raise HTTPException(status_code=400, detail="carry_on is true or false")
        turn = dict(actor=actor, via=via, agent=body["agent"], thread=body["thread"],
                    text=body["text"], unattended=unattended, allow_tools=allow_tools,
                    phone=phone, phone_steps=phone_steps,
                    wait=float(wait) if wait is not None else None, came_by=came_by,
                    carry_on=carry_on, label=label)
        # What to do with the answer if the caller has stopped waiting by
        # the time the turn ends: "send" it to the person, or "keep" it
        # (the run's record has it). A schedule's time limit can run out
        # with the turn still going here, and a brief written to nobody
        # is a brief lost (Samay's notes/13).
        if_late = body.get("if_late")
        if if_late not in (None, "send", "keep"):
            raise HTTPException(status_code=400, detail="if_late is send or keep")
        if if_late is not None and not unattended:
            raise HTTPException(status_code=400,
                                detail="if_late goes with unattended: true")
        if stream:
            return _streamed(service, turn)
        reply = await service.deliver(**turn)
        if if_late == "send" and reply.text.strip() and await request.is_disconnected():
            await _send_late(service, reply, came_by)
        return answer_of(reply)

    @app.get("/runs/{run_id}/steps")
    async def run_steps(run_id: str,
                        authorization: str | None = Header(default=None)) -> dict:
        """One run, step by step (yantra.steps.v1): each tool, what it was
        given, what came back, when, how long, who said yes. What Samay
        shows for a schedule's run on this road."""
        check(authorization)
        from dvara.runsteps import NoSteps
        try:
            return service.run_steps(run_id)
        except NoSteps as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None

    @app.post("/ask")
    async def ask(request: Request,
                  authorization: str | None = Header(default=None)) -> dict:
        """Put ONE question to a person and wait for their answer.

        For a run Dvara is not running -- Samay's direct road, Yantra
        started with nobody at it -- that met a call nobody allowed ahead
        of time. The question goes where every other question here goes,
        the person's chat with two buttons, through the same owner's
        rules (service.ask); the reply is the decision, after at most
        ``timeout`` seconds. 200 either way: "they said no" and "nobody
        answered" are answers, not errors.
        """
        check(authorization)
        body = await request.json()
        missing = [f for f in ("actor", "tool", "summary")
                   if not isinstance(body.get(f), str) or not body[f].strip()]
        if missing:
            raise HTTPException(status_code=400,
                                detail=f"missing or empty: {', '.join(missing)}")
        arguments = body.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise HTTPException(status_code=400, detail="arguments is an object")
        timeout = body.get("timeout")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
                or timeout <= 0:
            raise HTTPException(status_code=400, detail="timeout is seconds, more than 0")
        try:
            answer = await service.ask(
                actor=body["actor"], tool=body["tool"], summary=body["summary"],
                arguments=arguments, timeout=float(timeout),
                agent=str(body.get("agent") or ""), thread=str(body.get("thread") or ""))
        except Refused as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"approved": answer.approved, "reason": answer.reason or "",
                "code": "" if answer.approved else answer.code or "",
                "via": answer.via or ""}

    @app.post("/phone/ready")
    async def phone_ready(request: Request,
                          authorization: str | None = Header(default=None)) -> dict:
        """Whether a person's phone is free for a run Dvara isn't running
        (service.phone_ready): ``{"go": true}``, or ``{"go": false,
        "said": why}``. It may take a while: a phone in someone's hand is
        waited on up to ten minutes, a locked one the schedule's wait."""
        check(authorization)
        body = await request.json()
        actor = body.get("actor")
        if not isinstance(actor, str) or not actor.strip():
            raise HTTPException(status_code=400, detail="missing or empty: actor")
        wait = body.get("wait", 0)
        if isinstance(wait, bool) or not isinstance(wait, (int, float)) or wait < 0:
            raise HTTPException(status_code=400, detail="wait is seconds, 0 or more")
        try:
            phone = body.get("phone", True)
            if not isinstance(phone, bool) and not (
                    isinstance(phone, str) and PHONE_NAME.match(phone)):
                raise HTTPException(status_code=400,
                                    detail="phone is true or one phone's name")
            skip = await service.phone_ready(actor=actor, wait=float(wait),
                                             about=str(body.get("about") or ""),
                                             phone=phone)
        except Refused as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"go": skip is None, "said": skip or ""}

    @app.post("/call")
    async def call(request: Request,
                   authorization: str | None = Header(default=None)) -> dict:
        """One tool, once, as one person, with no model (service.call):
        a watch's look, made with its person's own accounts. 200 with
        ``yantra.call.v1`` either way -- a tool that failed or was refused
        is the look's answer; 404 for a person watches are off for.
        ``pictures: true`` hands back a picture the tool answered with (a
        camera's snapshot) inline, for a look that will be seen."""
        check(authorization)
        body = await request.json()
        missing = [f for f in ("actor", "agent", "tool")
                   if not isinstance(body.get(f), str) or not body[f].strip()]
        if missing:
            raise HTTPException(status_code=400,
                                detail=f"missing or empty: {', '.join(missing)}")
        arguments = body.get("args") or {}
        if not isinstance(arguments, dict):
            raise HTTPException(status_code=400, detail="args is an object")
        allow_tools = body.get("allow_tools") or []
        if not isinstance(allow_tools, list) or not all(
                isinstance(g, str) for g in allow_tools):
            raise HTTPException(status_code=400,
                                detail="allow_tools is a list of grants")
        try:
            came_by, label = body.get("came_by"), body.get("label") or ""
            return await service.call(actor=body["actor"], agent=body["agent"],
                                      tool=body["tool"], arguments=arguments,
                                      allow_tools=allow_tools,
                                      came_by=came_by if isinstance(came_by, str) else None,
                                      label=label if isinstance(label, str) else "",
                                      pictures=body.get("pictures") is True)
        except Refused as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None

    @app.get("/reading")
    async def reading(actor: str, name: str,
                      authorization: str | None = Header(default=None)) -> dict:
        """A shared reading of Prahari's as it was last read, for one person
        (service.reading); 404 when they have none by that name."""
        check(authorization)
        try:
            return await service.reading(actor=actor, name=name)
        except Refused as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None

    @app.post("/mail-login")
    async def mail_login(request: Request,
                         authorization: str | None = Header(default=None)) -> dict:
        """A person's mail login from their own Setu folder, for the mailbox
        Prahari keeps open for them (service.mail_login). Setu's refusal is
        the answer (``{"error": ...}``); 404 for a person watches are off for."""
        check(authorization)
        body = await request.json()
        actor, ref = body.get("actor"), body.get("ref")
        if not isinstance(actor, str) or not actor or not isinstance(ref, str) or not ref:
            raise HTTPException(status_code=400, detail="missing or empty: actor, ref")
        try:
            return await service.mail_login(actor=actor, ref=ref)
        except Refused as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None

    @app.post("/notify")
    async def notify(request: Request,
                     authorization: str | None = Header(default=None)) -> dict:
        """Tell a person something, on their own channels (notices.py).

        200 says where it went: ``sent`` now, ``kept`` for an adapter to
        collect, or neither -- a person with no channel, said as
        ``nowhere: true`` rather than as an error, because the caller
        asked a fair question and that is its answer.

        ``taps``: at most three ``{word, label}`` a channel draws as buttons
        under it -- a press sends ``word`` as if the person typed it, so
        it does only what typing it would (Vidhi's Yes and No are
        ``/routines yes CODE``). Each word is a slash word: a button can
        never say something to the agent in the person's name.
        """
        check(authorization)
        body = await request.json()
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=400, detail="missing or empty: text")
        taps = _taps(body.get("taps"))
        actor, via = _whom(body)
        try:
            who, sent = await service.notify(text=text, actor=actor, via=via,
                                             extra={"taps": taps} if taps else None)
        except Refused as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"actor": who, "sent": sent.sent, "kept": sent.kept,
                "failed": sent.failed, "nowhere": sent.nowhere}

    @app.post("/push/answer")
    async def push_answer(request: Request,
                          authorization: str | None = Header(default=None)) -> dict:
        """Keep or Not now, pressed on a notification, ntfy's (push.py) or the
        home page's own (webpush.py, which sends ``via: page`` and shows the
        answer itself): ``{actor, agent, offer, word, mark}``. An offer of ``tap`` is a
        routine's question answered (``/routines yes CODE``). Only a mark made for exactly
        those is taken; then it is the same word the page's button sends,
        in the person's page chat. An offer of ``remember:MARKS`` is a look
        back's Keep or No: the facts kept or turned down by their words, as
        the page's buttons do, and the answer sent back to the phone."""
        check(authorization)
        body = await request.json()
        if service.web is None or (service.push is None and service.webpush is None):
            raise HTTPException(status_code=404, detail="no push here")
        by_page = body.get("via") == "page"

        async def back(actor: str, said: str) -> None:
            """The answer, back on the phone that pressed in the ntfy app."""
            if service.push is not None and not by_page:
                with suppress(Exception):
                    await service.push.notice(service.push.topic(actor), said)
        from dvara.push import TAP, marked, tapped
        fields = [str(body.get(f) or "") for f in ("actor", "agent", "offer", "word")]
        if fields[2] == TAP and all(fields):
            # a routine's question, answered from the notification: the
            # same /routines words the chat's buttons send, never a turn
            actor, word = fields[0], fields[3]
            if not tapped(service.state, actor, word, body.get("mark") or ""):
                raise HTTPException(status_code=403, detail="that button isn't one of ours")
            if service.vidhi is None:
                raise HTTPException(status_code=404, detail="no routines here")
            said = await service.routines.answer(actor, word, via="page" if by_page else "ntfy",
                                                 is_owner=actor == service.owner)
            await back(actor, said)
            return {"said": said}
        if not all(fields) or not marked(service.state, *fields, body.get("mark") or ""):
            raise HTTPException(status_code=403, detail="that button isn't one of ours")
        actor, agent, offer, word = fields
        service.refresh()
        from dvara.push import REMEMBER
        if offer.startswith(REMEMBER):
            # what a look back noticed: the facts found again by their marks
            facts = service.offered_by_marks(actor, offer[len(REMEMBER):].split("."))
            try:
                said, _ = await service.answer_offered(actor, agent, facts,
                                                       keep=word == "keep")
            except (Refused, ConfigProblem) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            await back(actor, said)
            return {"said": said}
        try:
            service.web.say(actor, agent, f"/skills {word} {offer}")
        except Refused as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"said": f"/skills {word} {offer}"}

    @app.get("/notices")
    async def notices(channel: str,
                      authorization: str | None = Header(default=None)) -> dict:
        """Notices waiting for a channel adapter in another process --
        each handed over once, oldest first."""
        check(authorization)
        return {"notices": [n.as_dict() for n in service.notices.take(channel)]}

    # ---- the web channel (web.py): a page's chat, as a trusted caller -----

    def web_for(actor: object) -> Any:
        """The web channel and a person on it, or the reason not."""
        if service.web is None:
            raise HTTPException(status_code=404,
                                detail="this service has no web channel; "
                                       "start it with --web")
        if not isinstance(actor, str) or not actor.strip():
            raise HTTPException(status_code=400, detail="missing or empty: actor")
        try:
            service.actors.get(actor)
        except Refused as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return service.web

    @app.get("/web")
    async def web_look(actor: str = "", after: int = 0,
                       authorization: str | None = Header(default=None)) -> dict:
        """A person's lines after ``after``, the agents they may talk to,
        what is running, and the questions and held turns waiting for
        them -- everything a page draws, in one look."""
        check(authorization)
        service.refresh()
        return web_for(actor).look(actor, max(0, after))

    @app.get("/web/notices")
    async def web_notices(actor: str = "",
                          authorization: str | None = Header(default=None)) -> dict:
        """What was sent to this person without their asking, newest first,
        including what ``/new`` cleared from the chat (web.py)."""
        check(authorization)
        book = web_for(actor).book
        rows = [ln.as_dict() for ln in book.notices(actor)]
        still = {" ".join(o.statement.split()) for o in service.offered.get(actor)}
        for row in rows:
            if row.get("remember"):
                # which of what it listed still wait: those get buttons
                row["remember"] = {**row["remember"], "waiting": [
                    s for s in row["remember"].get("items") or []
                    if " ".join(s.split()) in still]}
        return {"notices": rows,
                # how far they've read, on any page or address (the bell)
                "read": book.read_upto(actor)}

    @app.post("/web/notices/read")
    async def web_notices_read(request: Request,
                               authorization: str | None = Header(default=None)) -> dict:
        """``{actor, upto}``: their notices read up to that line, for every
        page they open; never moves back."""
        check(authorization)
        body = await request.json()
        actor = body.get("actor")
        book = web_for(actor).book
        upto = body.get("upto")
        if not isinstance(upto, int) or isinstance(upto, bool):
            raise HTTPException(status_code=400, detail="upto must be a line number")
        return {"read": book.mark_read(actor, upto)}

    @app.post("/web/message")
    async def web_say(request: Request,
                      authorization: str | None = Header(default=None)) -> dict:
        """Say something on the page. Answers at once with the line
        written; the agent's answer is a later line (web.py)."""
        check(authorization)
        body = await request.json()
        web = web_for(body.get("actor"))
        try:
            attachments = _attachments(body.get("files"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        missing = [f for f in ("agent",) + (() if attachments else ("text",))
                   if not isinstance(body.get(f), str) or not body[f].strip()]
        if missing:
            raise HTTPException(status_code=400,
                                detail=f"missing or empty: {', '.join(missing)}")
        service.refresh()
        try:
            line = web.say(body["actor"], body["agent"], body.get("text") or "",
                           attachments, conversation=body.get("conversation")
                           if isinstance(body.get("conversation"), str) else None,
                           new=body.get("new") is True)
        except Refused as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"line": line.as_dict()}

    @app.post("/web/asks/{ask_id}")
    async def web_answer(ask_id: str, request: Request,
                         authorization: str | None = Header(default=None)) -> dict:
        """A question answered from the page -- the same desk, the same
        first-answer-wins, as Telegram's buttons."""
        check(authorization)
        body = await request.json()
        web_for(body.get("actor"))
        if not isinstance(body.get("approve"), bool):
            raise HTTPException(status_code=400,
                                detail="approve must be true or false")
        if service.asks is None:
            raise HTTPException(status_code=404,
                                detail="this service does not escalate")
        try:
            landed = service.asks.answer(ask_id, actor=body["actor"],
                                         approve=body["approve"], via="web",
                                         for_turn=_for_turn(body))
        except NotYours:
            raise HTTPException(status_code=403,
                                detail="that question was put to somebody else") from None
        if not landed:
            raise HTTPException(status_code=404,
                                detail="that question is not waiting any more")
        return {"answered": True, "approved": body["approve"]}

    @app.post("/web/holds/{hold_id}")
    async def web_carry_on(hold_id: str, request: Request,
                           authorization: str | None = Header(default=None)) -> dict:
        """A held turn answered from the page; what it comes to is a line."""
        check(authorization)
        body = await request.json()
        web = web_for(body.get("actor"))
        answers = body.get("answers")
        if not isinstance(answers, dict) or not answers:
            raise HTTPException(
                status_code=400,
                detail="answers must map each waiting call's id to true, "
                       "false, or a reason")
        try:
            web.carry_on(hold_id, body["actor"], answers, for_task=_for_turn(body))
        except NotYourHold:
            raise HTTPException(status_code=403,
                                detail="that held turn ran as somebody else") from None
        except NoSuchHold as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"started": True}

    @app.get("/web/push")
    async def web_push(actor: str = "",
                       authorization: str | None = Header(default=None)) -> dict:
        """The person's own ntfy topic, for their page to show them how to
        subscribe (push.py); ``topic`` None when there is no ntfy server.
        ``key`` is what their browser subscribes with for notices of its own
        (webpush.py), None without it; ``devices`` a mark for each that
        already does, by which a browser knows its own."""
        check(authorization)
        web_for(actor)
        there = service.webpush
        return {"topic": service.push.topic(actor) if service.push else None,
                "key": there.key() if there else None,
                "devices": there.marks(actor) if there else []}

    @app.post("/web/push/device")
    async def web_push_device(request: Request,
                              authorization: str | None = Header(default=None)) -> dict:
        """Notices on in this browser: ``{actor, subscription, name}``, the
        subscription as the browser gave it. A first notice goes at once, so
        the person sees it work; if it can't, the device isn't kept."""
        check(authorization)
        body = await request.json()
        web_for(body.get("actor"))
        there, actor = service.webpush, body["actor"]
        if there is None:
            raise HTTPException(status_code=404, detail="no notices in a browser here")
        from dvara.webpush import NotADevice
        try:
            await there.turn_on(actor, body.get("subscription"), str(body.get("name") or ""))
        except NotADevice as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except Exception as exc:
            raise HTTPException(status_code=502, detail="couldn't send a first notice: "
                                f"{exc}") from None
        return {"devices": there.marks(actor)}

    @app.post("/web/push/forget")
    async def web_push_forget(request: Request,
                              authorization: str | None = Header(default=None)) -> dict:
        """Notices off: ``{actor, endpoint}`` for one browser, or every one of
        theirs with no ``endpoint``. Takes someone no longer in the actors
        file, whose devices must go too."""
        check(authorization)
        body = await request.json()
        actor, endpoint = body.get("actor"), body.get("endpoint")
        if not isinstance(actor, str) or not actor:
            raise HTTPException(status_code=400, detail="missing: actor")
        if endpoint is not None and not isinstance(endpoint, str):
            raise HTTPException(status_code=400, detail="endpoint must be text")
        there = service.webpush
        return {"gone": there.forget(actor, endpoint or None) if there else 0}

    @app.post("/web/accounts-page")
    async def web_accounts_page(request: Request,
                                authorization: str | None = Header(default=None)) -> dict:
        """The person's one-time link to their own Setu page, as
        ``/accounts page`` makes it: ``url`` (None when there is none to
        make) and ``said``, the words that explain either way."""
        check(authorization)
        body = await request.json()
        actor = body.get("actor")
        web_for(actor)
        url, said = await service.accounts_page(actor)
        return {"url": url, "said": said}

    # ---- past conversations (past.py): the page's history -------------------

    @app.get("/web/chats")
    async def web_chats(actor: str = "", q: str = "",
                        authorization: str | None = Header(default=None)) -> dict:
        """Every conversation this person has had, with every agent, newest
        first; ``q`` keeps the ones that say every word (marked in each
        row's ``snippet`` between \\u0002 and \\u0003)."""
        check(authorization)
        web_for(actor)
        return {"rows": service.past.page_rows(actor, q)}

    @app.get("/web/chats/{conversation_id}")
    async def web_chat(conversation_id: str, actor: str = "",
                       authorization: str | None = Header(default=None)) -> dict:
        """One conversation to read: its row, its entries (tools and all)
        and its transcript. Only ever the person's own."""
        check(authorization)
        web_for(actor)
        kept = service.past.read(actor, conversation_id)
        if kept is None:
            raise HTTPException(status_code=404, detail="that conversation is gone")
        return {**kept, "agent": kept["folder"],
                "open": conversation_id in service.past.open_ids(actor)}

    @app.get("/web/chats/{conversation_id}/export")
    async def web_chat_export(conversation_id: str, actor: str = "", as_: str = Query(
                                  default="md", alias="as"),
                              authorization: str | None = Header(default=None)) -> Response:
        """One conversation as a Markdown file to share (past.py): words,
        answers, the tools' names. ``?as=pdf``: printed by this machine's
        browser (printed.py); 503 when there is none. Only ever the
        person's own."""
        check(authorization)
        web_for(actor)
        kept = service.past.read(actor, conversation_id)
        if kept is None:
            raise HTTPException(status_code=404, detail="that conversation is gone")
        from urllib.parse import quote

        from yantra.history import export_markdown, export_name
        if as_ == "pdf":
            import tempfile

            from dvara import printed
            with tempfile.TemporaryDirectory(prefix="dvara-pdf-") as tmp:
                try:
                    made = await printed.pdf_to(Path(tmp), kept, agent=kept["folder"] or "Agent",
                                                zone=service.actors.get(actor).zone)
                except printed.Unprinted as exc:
                    raise HTTPException(status_code=503,
                                        detail=f"no PDF here: {exc}") from None
                raw = made.read_bytes()
            return Response(raw, media_type="application/pdf", headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(made.name)}"})
        return Response(export_markdown(kept, agent=kept["folder"] or "Agent"),
                        media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition":
                                 f"attachment; filename*=UTF-8''{quote(export_name(kept))}"})

    @app.delete("/web/chats/{conversation_id}")
    async def web_chat_delete(conversation_id: str, actor: str = "",
                              authorization: str | None = Header(default=None)) -> dict:
        """Gone for good. Not one open in a chat elsewhere (Telegram, a
        puck): its next turn would write it again. Its own page chat is
        closed with it, unless it is answering right now."""
        check(authorization)
        web_for(actor)
        on_page = service.past.page_keys(actor, conversation_id)
        if set(service.past.open_on(actor, conversation_id)) - set(on_page):
            raise HTTPException(status_code=409,
                                detail="that conversation is open in a chat now -- "
                                       "start a new one there first (/new)")
        if any(service.busy(k) for k in on_page):
            raise HTTPException(status_code=409,
                                detail="that conversation is answering now -- "
                                       "delete it once it has answered")
        if not service.past.delete(actor, conversation_id):
            raise HTTPException(status_code=404, detail="that conversation is gone")
        for key in on_page:
            service.close_chat(key)
        return {"deleted": conversation_id}

    @app.post("/web/chats/{conversation_id}/rename")
    async def web_chat_rename(conversation_id: str, request: Request,
                              authorization: str | None = Header(default=None)) -> dict:
        """``{actor, title}``: the person's own title for it, which search
        finds too; an empty title gives its first words back."""
        check(authorization)
        body = await request.json()
        actor = body.get("actor")
        web_for(actor)
        title = body.get("title")
        if not isinstance(title, str):
            raise HTTPException(status_code=400, detail="title must be words")
        if not service.past.rename(actor, conversation_id, title):
            raise HTTPException(status_code=404, detail="that conversation is gone")
        return {"renamed": conversation_id}

    @app.post("/web/chats/{conversation_id}/pin")
    async def web_chat_pin(conversation_id: str, request: Request,
                           authorization: str | None = Header(default=None)) -> dict:
        """``{actor, pinned}``: kept above the newest in the list, or not."""
        check(authorization)
        body = await request.json()
        actor = body.get("actor")
        web_for(actor)
        pinned = body.get("pinned", True)
        if not isinstance(pinned, bool):
            raise HTTPException(status_code=400, detail="pinned must be true or false")
        if not service.past.pin(actor, conversation_id, pinned):
            raise HTTPException(status_code=404, detail="that conversation is gone")
        return {"pinned": pinned}

    # ---- what they turned down with /remember not (remembering.py) ----------

    @app.get("/web/declined")
    async def web_declined(actor: str = "",
                           authorization: str | None = Header(default=None)) -> dict:
        """What this person turned down, newest first, and how many facts
        wait for their /remember."""
        check(authorization)
        web_for(actor)
        return {"declined": service.offered.declined(actor)[::-1],
                "waiting": len(service.offered.get(actor))}

    @app.post("/web/declined")
    async def web_undecline(request: Request,
                            authorization: str | None = Header(default=None)) -> dict:
        """``{actor, undo: [statement, …]}``: those may be offered again,
        back on the waiting list -- not kept; /remember N keeps. By the
        words, not a number, so a list drawn a minute ago can't undo the
        wrong one."""
        check(authorization)
        body = await request.json()
        actor = body.get("actor")
        web_for(actor)
        undo = body.get("undo")
        if not isinstance(undo, list) or not all(isinstance(u, str) for u in undo):
            raise HTTPException(status_code=400, detail="undo must be a list of facts")
        back = service.offered.undecline(actor, undo)
        return {"back": back, "declined": service.offered.declined(actor)[::-1],
                "waiting": len(service.offered.get(actor))}

    @app.post("/web/remember")
    async def web_remember(request: Request,
                           authorization: str | None = Header(default=None)) -> dict:
        """``{actor, agent, keep: [fact, …]}`` or ``{…, decline: [...]}``:
        a look back's notice answered from its buttons, as /remember N and
        /remember not N -- by the words, so a notice read late can't keep
        the wrong one (service.answer_offered)."""
        check(authorization)
        body = await request.json()
        actor, agent = body.get("actor"), body.get("agent")
        web_for(actor)
        keep, decline = body.get("keep"), body.get("decline")
        facts = keep if keep is not None else decline
        if not isinstance(agent, str) or (keep is None) == (decline is None) \
                or not isinstance(facts, list) or not facts \
                or not all(isinstance(f, str) and f.strip() for f in facts):
            raise HTTPException(status_code=400,
                                detail="agent, and one of keep or decline as a list of facts")
        try:
            said, left = await service.answer_offered(actor, agent, facts,
                                                      keep=keep is not None)
        except (Refused, ConfigProblem) as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from None
        return {"said": said, "waiting": left}

    @app.post("/web/forget")
    async def web_forget(request: Request,
                         authorization: str | None = Header(default=None)) -> dict:
        """``{actor, agent, id}``: one memory forgotten, as ``/memory forget
        ID`` -- the Undo beside what a turn kept on its own (note 77)."""
        check(authorization)
        body = await request.json()
        actor, agent, memory_id = body.get("actor"), body.get("agent"), body.get("id")
        web_for(actor)
        if not isinstance(agent, str) or not isinstance(memory_id, str) or not memory_id:
            raise HTTPException(status_code=400, detail="agent and id are needed")
        try:
            said = await service.forget(actor, agent, memory_id)
        except (Refused, ConfigProblem) as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from None
        forgot = said.startswith("Forgot ")
        line = body.get("line")
        if forgot and isinstance(line, int):
            # the line remembers it, so a page drawn again shows no Undo
            book = service.web.book
            shown = book.get(actor, line)
            if shown is not None and shown.extra.get("kept"):
                book.stamp(actor, line, {"kept": [
                    {**k, "forgot": True} if k.get("id") == memory_id.lstrip("#") else k
                    for k in shown.extra["kept"]]})
        return {"said": said, "forgot": forgot}

    @app.get("/web/file")
    async def web_file(actor: str = "", line: int = 0, n: int = 0,
                       authorization: str | None = Header(default=None)) -> Any:
        """A file a line carried, by line and number."""
        check(authorization)
        path = web_for(actor).file(actor, line, n)
        if path is None:
            raise HTTPException(status_code=404, detail="no such file any more")
        return FileResponse(path, filename=path.name)

    @app.get("/web/steps")
    async def web_steps(actor: str = "", line: int = 0,
                        authorization: str | None = Header(default=None)) -> dict:
        """What an answer's turn did, step by step (yantra.steps.v1), with
        each step said in a line (``said``) as the terminal's /steps says it."""
        check(authorization)
        from yantra import steps

        from dvara.runsteps import NoSteps
        try:
            view = web_for(actor).steps(actor, line)
        except NoSteps as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        if view is None:
            raise HTTPException(status_code=404, detail="that answer has no steps")
        return {**view, "said": [steps.step_line(s) for s in view["steps"]]}

    @app.get("/web/steps/picture")
    async def web_steps_picture(actor: str = "", line: int = 0, step: int = 0, n: int = 0,
                                authorization: str | None = Header(default=None)) -> Any:
        """A picture a step's tool returned (a screenshot), by line, step and
        number, as its own image."""
        check(authorization)
        from dvara.runsteps import NoSteps
        try:
            got = web_for(actor).picture(actor, line, step, n)
        except NoSteps as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        if got is None:
            raise HTTPException(status_code=404, detail="no such picture")
        return Response(got[0], media_type=got[1], headers={"Cache-Control": "no-store"})

    @app.get("/web/steps/export")
    async def web_steps_export(actor: str = "", line: int = 0,
                               authorization: str | None = Header(default=None)) -> Any:
        """The same turn as a file for a bug report (Markdown), which says
        at its top that it holds what the tools read."""
        check(authorization)
        from yantra import steps

        from dvara.runsteps import NoSteps
        try:
            view = web_for(actor).steps(actor, line)
        except NoSteps as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        if view is None:
            raise HTTPException(status_code=404, detail="that answer has no steps")
        return Response(steps.markdown(view), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition":
                                 f'attachment; filename="steps-{view.get("run")}.md"'})

    @app.get("/web/spoken")
    async def web_spoken(actor: str = "", line: int = 0,
                         authorization: str | None = Header(default=None)) -> Any:
        """An answer's line read aloud, as WAV (spoken.py)."""
        check(authorization)
        from dvara.spoken import Unspoken

        try:
            path = await web_for(actor).spoken(actor, line)
        except Unspoken as exc:
            raise HTTPException(status_code=503,
                                detail=f"answers can't be read aloud here: {exc}") from None
        if path is None:
            raise HTTPException(status_code=404, detail="no answer on that line")
        return FileResponse(path, media_type="audio/wav")

    @app.get("/asks")
    async def asks(actor: str | None = None, channel: str | None = None,
                   channel_id: str | None = None,
                   authorization: str | None = Header(default=None)) -> dict:
        """Questions standing right now, oldest first.

        Unfiltered by default, because one adapter may serve several
        people. ``?actor=`` narrows to one of them; ``?channel=&channel_id=``
        narrows to the same person named the way the adapter knows them.

        ONE PERSON IS ONE QUEUE. A question raised by a turn that came in
        over HTTP is listed here for the same actor as one raised in a
        chat, because the person is the same person -- which is the whole
        of what the channel table in ``actors.toml`` bought.
        """
        check(authorization)
        if service.asks is None:
            return {"asks": []}
        if channel is not None or channel_id is not None:
            if actor is not None:
                raise HTTPException(
                    status_code=400,
                    detail="name a person with actor or with "
                           "channel+channel_id, not both")
            actor = _resolve(service, channel, channel_id)
        return {"asks": [ask.as_dict() for ask in service.asks.pending(actor)]}

    @app.post("/asks/{ask_id}")
    async def answer(ask_id: str, request: Request,
                     authorization: str | None = Header(default=None)) -> dict:
        """Release a waiting turn, one way or the other.

        ``approve`` MUST BE A JSON BOOLEAN. Accepting anything truthy
        would make the string "no" an approval, which is the exact shape
        of the bug that ends with a shell command nobody agreed to: a
        channel adapter forwarding a person's literal words into a field
        that was expecting a decision.
        """
        check(authorization)
        body = await request.json()
        actor, via = _whom(body)
        # Where the answer came from, for the Run. A caller that named a
        # channel is standing in that channel's doorway and says so; one
        # that asserted an actor id is a bridge whose own name this
        # service does not know, and "http" is the honest answer rather
        # than a guess at which app the person was holding.
        door = via.kind if via is not None else "http"
        if via is not None:
            actor = _resolve(service, via.kind, via.id)
        if not isinstance(body.get("approve"), bool):
            raise HTTPException(status_code=400,
                                detail="approve must be true or false")
        if service.asks is None:
            raise HTTPException(status_code=404,
                                detail="this service does not escalate")
        try:
            landed = service.asks.answer(ask_id, actor=actor,
                                         approve=body["approve"], via=door,
                                         for_turn=_for_turn(body))
        except NotYours:
            # Distinguished from 404 deliberately. Both sides of this line
            # are inside the owner's trust boundary, and a routing bug in
            # an adapter that looked like an expired question would be an
            # afternoon lost; the id was already known to whoever sent it.
            raise HTTPException(
                status_code=403,
                detail="that question was put to somebody else") from None
        if not landed:
            raise HTTPException(
                status_code=404,
                detail="no question with that id is waiting -- it was "
                       "answered, it timed out, or the turn behind it went "
                       "away")
        return {"answered": True, "approved": body["approve"]}

    @app.get("/holds")
    async def holds(actor: str | None = None, channel: str | None = None,
                    channel_id: str | None = None,
                    authorization: str | None = Header(default=None)) -> dict:
        """Held turns that can still be answered, oldest first.

        Filtered exactly as ``/asks`` is, and for the same reason: one
        adapter may serve several people, and one person is one queue.
        """
        check(authorization)
        if channel is not None or channel_id is not None:
            if actor is not None:
                raise HTTPException(
                    status_code=400,
                    detail="name a person with actor or with "
                           "channel+channel_id, not both")
            actor = _resolve(service, channel, channel_id)
        return {"holds": [hold.as_dict()
                          for hold in service.holds.pending(actor)]}

    @app.post("/holds/{hold_id}")
    async def carry_on(hold_id: str, request: Request,
                       authorization: str | None = Header(default=None)
                       ) -> dict:
        """Answer a held turn, and reply with what it came to.

        ``answers`` maps each waiting call's id to true, false, or the
        person's reason for refusing it as a string. ONLY A JSON BOOLEAN
        APPROVES, for the reason ``/asks/{id}`` insists on one: the
        string "yes" is a refusal whose reason is "yes", never a yes.
        """
        check(authorization)
        body = await request.json()
        actor, via = _whom(body)
        door = via.kind if via is not None else "http"
        if via is not None:
            # Resolved here, as /asks/{id} does, so an identity the roster
            # has never heard of is the same 404 on both answer paths.
            actor = _resolve(service, via.kind, via.id)
        answers = body.get("answers")
        if not isinstance(answers, dict) or not answers:
            raise HTTPException(
                status_code=400,
                detail="answers must map each waiting call's id to true, "
                       "false, or a reason")
        try:
            reply = await service.resume(hold_id, answers=answers,
                                         actor=actor, door=door,
                                         for_task=_for_turn(body))
        except NotYourHold:
            raise HTTPException(
                status_code=403,
                detail="that held turn ran as somebody else") from None
        except NoSuchHold as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except Refused as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"text": reply.text, "ok": reply.ok, "run_id": reply.run_id,
                "agent": reply.agent, "actor": reply.actor,
                "stop_reason": reply.stop_reason, "detail": reply.detail,
                "cost_usd": reply.cost_usd, "receipt": reply.receipt,
                "held": reply.held.as_dict() if reply.held else None,
                "kept": kept_of(reply)}

    return app


async def _send_late(service, reply, came_by: str) -> None:
    """A finished answer whose caller hung up, to its person's channels."""
    said = (f"Finished after {came_by.capitalize()} had stopped waiting "
            f"({reply.agent}):\n\n{reply.text}")
    if reply.kept:
        said = f"{said}\n\n{remembering.kept_line(list(reply.kept))}"
    try:
        await service.notify(text=said, actor=reply.actor, via=None)
    except Refused:
        pass        # nobody to tell: the run's record still has it


def answer_of(reply) -> dict:
    """A turn's reply as ``POST /message`` answers it."""
    return {

        "text": reply.text,
        "ok": reply.ok,
        "run_id": reply.run_id,
        "agent": reply.agent,
        # Who the turn actually ran as. A caller that arrived with a
        # channel identity has never seen an actor id, and needs one
        # to answer a question this turn may have raised.
        "actor": reply.actor,
        "stop_reason": reply.stop_reason,
        "detail": reply.detail,
        "cost_usd": reply.cost_usd,
        # A rendered line, beside the raw number rather than instead
        # of it. A channel can only print prose; anything that draws
        # a meter wants the float. Yantra's note 43 settled that
        # shape -- parsing the sentence back into the number is how
        # the two drift apart.
        "receipt": reply.receipt,
        # The turn stopped for approval nobody gave in time. The id is
        # what POST /holds/{id} answers; the calls are what to show.
        "held": reply.held.as_dict() if reply.held else None,
        # What only a person can fix, what was busy, what was refused
        # (Yantra's unattended.py) -- for the program that asked.
        "needs_person": list(reply.needs),
        "busy": list(reply.busy),
        "refused": list(reply.refused),
        # ``/file NAME`` answered: where the file is on this machine.
        # Named, not sent -- a bridge that wants the bytes is here and
        # can read it (files.py).
        "files": [str(f) for f in reply.files],
        # What the model kept about the person this turn, each with the
        # id ``/memory forget`` (or POST /web/forget) takes back (note 77).
        "kept": kept_of(reply),
    }


def kept_of(reply) -> list[dict]:
    return [{"id": short, "statement": statement} for short, statement in reply.kept]


def _streamed(service: Service, turn: dict) -> StreamingResponse:
    """``POST /message`` with ``"stream": true``: one JSON object a line.

    The turn's events as watch.py shapes them -- ``text``, ``using``,
    ``step`` -- then ``{"kind": "reply", ...}`` with exactly what the
    plain request would have answered. OPT IN, because the callers here
    are programs, and a program that reads one JSON body must keep
    getting one. A caller that hangs up mid-turn ends the stream, not the
    turn: it is answered and recorded as any other.
    """
    queue: asyncio.Queue = asyncio.Queue()

    async def run() -> None:
        try:
            reply = await service.deliver(**turn, watch=queue.put_nowait)
            queue.put_nowait({"kind": "reply", **answer_of(reply)})
        except Exception as exc:  # noqa: BLE001 -- the stream must end
            queue.put_nowait({"kind": "reply", "ok": False, "stop_reason": "error",
                              "text": "that went wrong at my end",
                              "detail": f"{type(exc).__name__}: {exc}"})
        finally:
            queue.put_nowait(None)

    job = asyncio.ensure_future(run())

    async def lines():
        while (item := await queue.get()) is not None:
            yield json.dumps(item) + "\n"
        await job

    return StreamingResponse(lines(), media_type="application/x-ndjson")


def _for_turn(body: dict) -> bool:
    """``"for_turn": true`` beside a yes: the rest of this task too
    (gate.put). Anything but a real true is a plain answer."""
    if body.get("for_turn", False) not in (True, False):
        raise HTTPException(status_code=400, detail="for_turn must be true or false")
    return body.get("for_turn") is True
