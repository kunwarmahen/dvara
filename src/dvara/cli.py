"""The operator's side of the door.

Yantra's CLI is flags all the way down, and for one interactive session
that is right: there is one thing to do and the flags describe how. A
service genuinely has modes -- serve it, talk to it, ask what it holds --
so this one has subcommands, and the two CLIs are different shapes
because they answer different questions.

``dvara say`` exists for a reason worth stating: it drives the service
DIRECTLY, in process, with no HTTP and no channel. It is how you rehearse
a package against a local model before any bot token exists, and it is
how the receipts in the notes were produced.

    dvara agents --root ~/agents
    dvara say --actor mahen --agent researcher "what changed today?"
    dvara runs --actor mahen
    dvara held --actor mahen
    dvara resume <hold id> --actor mahen --approve
    dvara serve --host 127.0.0.1 --port 8765
    dvara telegram --agent researcher
    dvara status --json
    dvara keeps --json
    dvara keeps --rehome OLD NEW     after a restore: paths under OLD now under NEW
    dvara page --as owner --port 8785

``--ask`` is where a front end becomes a channel. The escalating gate
needs somewhere to put a question and somewhere an answer can land, and
which of those two a front end supplies is the only thing that differs
between them: at a keyboard the question is printed and the answer is a
keystroke, so ``say`` supplies both halves; ``telegram`` sends the
question with two buttons on it and the press comes back through the poll
it never stopped running; a served process supplies neither, because the
answer is going to arrive over HTTP from an adapter that is talking to
somebody elsewhere.

``--on-timeout hold`` changes what happens when nobody answers: the turn
stops and waits instead of the call being refused (notes/16). ``held``
lists what is waiting and ``resume`` answers it -- from this keyboard,
for any conversation, because a held turn is on disk rather than in a
process.

``telegram`` and ``serve`` are the two ways a person who is not at this
keyboard gets in, and they are not alternatives. The bot runs the service
IN THIS PROCESS and reaches the desk directly; the HTTP surface is for an
adapter that is somewhere else.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
import tomllib
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from yantra import render_case

from dvara import patience, remembering, signins, version
from dvara.actors import ActorBook, Channel
from dvara.asks import DEFAULT_TIMEOUT, ON_TIMEOUT, Ask, AskDesk
from dvara.cases import append, case_from_run, unasserted
from dvara.claim import Claim
from dvara.errors import ConfigProblem, Refused
from dvara.gate import Policy
from dvara.holds import DEFAULT_KEEP, age_text
from dvara.roster import Roster
from dvara.rules import RuleBook
from dvara.service import KEEP_UNATTENDED, QUIET_FOR, Service
from dvara.telegram import POLL_SECONDS, TelegramBot

DEFAULT_ROOT = "~/dvara/agents"
DEFAULT_ACTORS = "~/dvara/actors.toml"
DEFAULT_POLICY = "policy.toml"     # beside the actors file
DEFAULT_STATE = "~/dvara/state"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dvara",
        description="the door your agents live behind",
        # An older Python 3.12 (Ubuntu 24.04's own is 3.12.3) reads a
        # command's --as as --ask or --ask-timeout cut short, and refuses it
        allow_abbrev=False,
    )
    parser.add_argument("--version", action=version.Show)
    parser.add_argument("--root", default=os.environ.get("DVARA_ROOT", DEFAULT_ROOT),
                        help="the OWNER-CONTROLLED directory of agent packages. "
                             "Agents are named, never pathed: nothing a caller "
                             "sends can reach outside this directory")
    parser.add_argument("--actors", default=os.environ.get("DVARA_ACTORS",
                                                           DEFAULT_ACTORS),
                        help="TOML file of the people this service serves")
    parser.add_argument("--policy", default=os.environ.get("DVARA_POLICY", ""),
                        help=f"TOML file of standing allow/deny/ask rules, "
                             f"matched per tool call. Optional: with none, "
                             f"every call that could change something is "
                             f"decided by the rung alone (default "
                             f"{DEFAULT_POLICY} beside the actors file, if it exists)")
    parser.add_argument("--state", default=os.environ.get("DVARA_STATE",
                                                          DEFAULT_STATE),
                        help="where sessions, run history and each person's "
                             "folder per agent live")
    parser.add_argument("--owner", default=None, metavar="ACTOR",
                        help="the person whose word keeps a fact for everyone's agents "
                             "(/remember for everyone); others' offers go to them "
                             "(default $DVARA_OWNER; none: only `dvara household`)")
    parser.add_argument("--provider", default=None,
                        help="override every package's provider (anthropic | "
                             "openai | responses | ollama)")
    parser.add_argument("--model", default=None,
                        help="override every package's model slug")
    parser.add_argument("--yolo", action="store_true",
                        help="let agents run every tool without asking. The "
                             "owner's half of the permission decision -- a "
                             "package that asks for yolo does not get it "
                             "unless this is set too")
    parser.add_argument("--ask", action="store_true",
                        help="escalate to a person instead of refusing. With "
                             "`say` the question is printed here and you "
                             "answer it; with `telegram` it arrives in their "
                             "chat with two buttons on it; with `serve` it "
                             "waits at GET /asks for whoever is talking to "
                             "that person")
    parser.add_argument("--ask-timeout", type=float, default=DEFAULT_TIMEOUT,
                        metavar="SECONDS",
                        help=f"how long a question waits before it is refused "
                             f"for silence (default {DEFAULT_TIMEOUT:g})")
    parser.add_argument("--on-timeout", choices=ON_TIMEOUT, default="deny",
                        help="what an unanswered question comes to. deny "
                             "(the default) refuses the call; hold stops the "
                             "turn where it is and keeps it for the person "
                             "to answer later, from `dvara held`, POST "
                             "/holds/ID, or the buttons in their chat")
    parser.add_argument("--sparsh", nargs="?", const="on", default=None,
                        metavar="PATH",
                        help="let the agents of the one person marked phone = true "
                             "in the actors file work the phone plugged into this "
                             "machine, through Sparsh; a held step (Send, Pay, "
                             "Delete) is asked on their channel. Never in a "
                             "scheduled run. Off unless asked for (PATH names the "
                             "sparsh program; also DVARA_SPARSH)")
    parser.add_argument("--samay", nargs="?", const="on", default=None,
                        metavar="PATH",
                        help="let each person's agent offer to do things later "
                             "or on a repeat, through Samay: their schedules, "
                             "run as them on this road, made only after they "
                             "say yes on their channel. Off unless asked for "
                             "(PATH names the samay program; also DVARA_SAMAY). "
                             "Set SAMAY_DVARA_URL and SAMAY_DVARA_TOKEN here "
                             "too: Samay checks each schedule against them")
    parser.add_argument("--prahari", nargs="?", const="on", default=None,
                        metavar="PATH",
                        help="let people's agents offer to tell them when "
                             "something happens (a price, a mail, a phone's "
                             "notification), through Prahari: watches made only "
                             "after they say yes on their channel, each looking "
                             "with its person's own accounts (POST /call). Off "
                             "unless asked for (PATH names the prahari program; "
                             "also DVARA_PRAHARI)")
    parser.add_argument("--prahari-for", default=None, metavar="ACTOR",
                        dest="prahari_for",
                        help="only these people get watches, a comma list "
                             "(default: everyone; also DVARA_PRAHARI_FOR)")
    parser.add_argument("--vidhi", nargs="?", const="on", default=None,
                        metavar="PATH",
                        help="let people run their routines (Vidhi) from a chat: "
                             "/routines on every channel, a run's questions "
                             "answered with buttons, and their agent able to "
                             "start one or install a ready one after they say "
                             "yes. Off unless asked for (PATH names the vidhi "
                             "program; also DVARA_VIDHI)")
    parser.add_argument("--memory", default=None, metavar="FILE",
                        help="where people's memories are kept, for a package "
                             "that asks for memory: an MCP config naming one "
                             "server (Smritikosh), started per turn for that "
                             "person with their own key from <state>/memory.json. "
                             "Unset: the package's own choice. Either way each "
                             "person's memories are filed under their own name "
                             "(also DVARA_MEMORY)")
    parser.add_argument("--keep-unattended", type=float,
                        default=KEEP_UNATTENDED / 86400, metavar="DAYS",
                        help=f"how long a finished conversation a program "
                             f"started (each scheduled run is one) keeps its "
                             f"history before it is let go; its runs stay in "
                             f"`dvara runs`, and its files in the person's "
                             f"folder with that agent (default "
                             f"{KEEP_UNATTENDED / 86400:g})")
    parser.add_argument("--ntfy", default=None, metavar="URL",
                        help="an ntfy server on your own network: every person's "
                             "notices are also posted to a topic of their own there, "
                             "for the ntfy app on their phone (also DVARA_NTFY)")
    parser.add_argument("--ntfy-click", default=None, metavar="URL",
                        help="where tapping such a notice opens, e.g. the home page "
                             "(also DVARA_NTFY_CLICK)")
    parser.add_argument("--quiet-for", type=float, default=QUIET_FOR / 60,
                        metavar="MINUTES",
                        help=f"look back over a conversation nobody has written "
                             f"in for this long, and send the person what it "
                             f"noticed for /remember; 0: only at /new (default "
                             f"{QUIET_FOR / 60:g})")
    parser.add_argument("--check-sign-ins", type=float, default=signins.EVERY / 3600,
                        metavar="HOURS",
                        help=f"how often every Setu folder's sign-ins are tried, "
                             f"and a refused one told to whoever can fix it; 0: "
                             f"never (default {signins.EVERY / 3600:g})")
    parser.add_argument("--hold-for", type=float, default=DEFAULT_KEEP,
                        metavar="SECONDS",
                        help=f"how long a held turn may wait for its answer "
                             f"(default {DEFAULT_KEEP:g}, a day)")

    subs = parser.add_subparsers(dest="command", required=True)

    subs.add_parser("agents", help="list the agents this service can offer")

    status = subs.add_parser(
        "status", help="is it serving, where, and what it would serve")
    status.add_argument("--json", dest="json_out", action="store_true",
                        help="print dvara.status.v1, for a program that "
                             "started this one")

    keeps = subs.add_parser(
        "keeps", help="where the agents, people and conversations are kept, "
                      "for a backup")
    keeps.add_argument("--json", dest="json_out", action="store_true",
                       help="print dvara.keeps.v1")
    keeps.add_argument("--rehome", nargs=2, metavar=("OLD", "NEW"),
                       help="after a restore on a new home: move the paths under OLD to "
                            "under NEW in Dvara's files and each person's Setu folder")
    keeps.add_argument("--setu", default=None, metavar="PROGRAM",
                       help="the setu program for the people's Setu folders "
                            "(default: setu on PATH)")

    page = subs.add_parser(
        "page", help="the owner's page: people, agents, runs, spending, each "
                     "person's files and schedules, and your own questions "
                     "answered, in a browser. Answers go "
                     "to the running door: set DVARA_TOKEN (and DVARA_URL if it "
                     "is not where `dvara status` says)")
    page.add_argument("--as", dest="owner", default="owner",
                      help="your id in the actors file: your own runs show what "
                           "was said, everyone else's only their shape "
                           "(default: owner)")
    page.add_argument("--host", default="127.0.0.1",
                      help="localhost by default, as for serve")
    page.add_argument("--port", type=int, default=8785)

    say = subs.add_parser("say", help="run one turn, in process, no HTTP")
    say.add_argument("text", help="what to say to the agent")
    # An actor id, OR a channel identity the actors file maps onto one.
    # The second exists so an owner can prove a mapping works before
    # wiring a bot to it: a bot that answers nothing tells you nothing
    # about WHICH of the two halves is wrong.
    who = say.add_mutually_exclusive_group(required=True)
    who.add_argument("--actor")
    who.add_argument("--as", dest="as_channel", metavar="KIND:ID",
                     help="speak as a channel identity from actors.toml, "
                          "e.g. --as telegram:8675309")
    say.add_argument("--agent", required=True)
    say.add_argument("--thread", default="cli")

    held = subs.add_parser("held", help="turns waiting for an answer")
    held.add_argument("--actor", default=None)

    resume = subs.add_parser(
        "resume", help="answer a held turn, and let it carry on")
    resume.add_argument("hold", help="the held turn's id, from `dvara held`")
    resume.add_argument("--actor", required=True,
                        help="who is answering; it must be who the turn ran as")
    verdict = resume.add_mutually_exclusive_group()
    verdict.add_argument("--approve", action="store_true",
                         help="approve every waiting call")
    verdict.add_argument("--refuse", nargs="?", const="", default=None,
                         metavar="REASON",
                         help="refuse every waiting call, with your reason "
                              "for the model if you give one")
    resume.add_argument("--call", action="append", default=[],
                        metavar="ID=yes|no|REASON",
                        help="answer one call, overriding --approve or "
                             "--refuse for it. Anything but yes or no is "
                             "a refusal in your words")

    runs = subs.add_parser("runs", help="what this service has been doing")
    runs.add_argument("--actor", default=None)
    runs.add_argument("--agent", default=None)
    runs.add_argument("--came-by", default=None, metavar="WAY",
                      help="only turns that came in this way: telegram, web, "
                           "samay, prahari, cli, http")
    runs.add_argument("--limit", type=int, default=20)

    case = subs.add_parser(
        "case", help="turn a recorded run into an eval case for its package")
    case.add_argument("run", help="a run id, or enough of one to be unique")
    case.add_argument("--because", default=None,
                      help="what was wrong with it. Required for a turn that "
                           "ended normally -- a wrong answer looks exactly "
                           "like a right one from out here")
    case.add_argument("--write", action="store_true",
                      help="append it to the package's evals/cases.toml "
                           "instead of printing it. You are editing a folder "
                           "you commit, so read it first")

    rules = subs.add_parser(
        "rules", help="your standing answers, and what each one has done")
    rules.add_argument("--days", type=int, default=30, metavar="N",
                       help="count over the last N days (default 30); 0 "
                            "counts everything ever recorded")

    grants = subs.add_parser(
        "grants", help="every standing yes in the house -- rules, people, schedules, "
                       "watches -- and what each was used for")
    grants.add_argument("--days", type=int, default=30, metavar="N",
                        help="count over the last N days (default 30); 0 counts "
                             "everything ever recorded")
    grants.add_argument("--json", action="store_true", dest="json_out",
                        help="the same, as dvara.grants.v1")

    telegram = subs.add_parser(
        "telegram", help="answer messages as a Telegram bot")
    telegram.add_argument(
        "--agent", required=True,
        help="the ONE agent this bot is. A bot token is an identity with a "
             "name and an @handle; a second agent is a second token and a "
             "second process, not a prefix on every message")
    telegram.add_argument(
        "--catch-up", action="store_true",
        help="answer the messages that arrived while this was down. Off by "
             "default: a day-old question answered now is a wrong answer, "
             "and a backlog of ten spends ten turns of somebody's allowance "
             "in one breath")
    telegram.add_argument(
        "--poll-seconds", type=int, default=POLL_SECONDS, metavar="SECONDS",
        help=f"how long each long poll holds the connection open "
             f"(default {POLL_SECONDS})")

    sets = subs.add_parser("settings", help="the owner's files, for a page: show them, "
                           "or change a person, the rules, an agent or a whole file "
                           "(JSON or text on stdin; checked before it's written)")
    sets.add_argument("what", choices=("show", "person", "rules", "agent", "text", "tool",
                                       "household"))
    sets.add_argument("name", nargs="?", help="the person, the agent, or the kind of "
                      "file for text (actors, policy, agent, prompt)")
    sets.add_argument("--agent", help="for text: which agent's agent.toml or prompt")
    sets.add_argument("--remove", action="store_true", help="the person or agent, gone "
                      "(an agent's folder is moved aside, never deleted); for tool, "
                      "the tool taken back (the skill stays a recipe)")
    sets.add_argument("--from-example", dest="from_example", metavar="NAME",
                      help="a new agent, copied from this example")
    sets.add_argument("--examples", metavar="DIR", help="where the example agents are")
    sets.add_argument("--person", help="for tool: whose learned skill")
    sets.add_argument("--skill", help="for tool: the learned skill to make a tool "
                      "(its script runs once as a test; kept only if it passes)")

    house = subs.add_parser("household", help="what everyone's agents know: list it, "
                            "add to it, forget from it, or answer an offer")
    house.add_argument("verb", nargs="?", default="list",
                       choices=("list", "add", "forget", "yes", "no"))
    house.add_argument("words", nargs="*", help="for add, the fact; otherwise its number")

    serve = subs.add_parser("serve", help="listen for channel adapters")
    serve.add_argument("--host", default="127.0.0.1",
                       help="localhost by default, deliberately: reaching the "
                            "network is a decision, not a default")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument(
        "--telegram", metavar="AGENT", default=None,
        help="also run a Telegram bot for AGENT, in THIS process. Two "
             "dvaras cannot share a --state directory, so this is how you "
             "have a bot and an HTTP surface at once -- one ask desk, one "
             "set of conversation locks, one ledger")
    serve.add_argument("--catch-up", action="store_true",
                       help="with --telegram: answer the messages that "
                            "arrived while this was down")
    serve.add_argument(
        "--web", action="store_true",
        help="the web channel: a page's chat (GET /web, POST "
             "/web/message), and every notice kept as a line for each "
             "person's page, whether or not they have Telegram")
    return parser


#: Commands that RUN A TURN, and therefore claim the state directory.
#: The read-only ones are absent on purpose -- see claim.py: looking at
#: your own ledger while the bot answers somebody is the most ordinary
#: thing an owner does.
CLAIMS = ("say", "serve", "telegram", "resume")


def _service(args) -> Service:
    desk = None
    if args.on_timeout == "hold" and not args.ask:
        raise ConfigProblem(
            "--on-timeout hold needs --ask: with nobody to ask, nothing "
            "can go unanswered")
    if args.ask:
        try:
            desk = AskDesk(timeout=args.ask_timeout,
                           on_timeout=args.on_timeout)
        except ValueError as exc:
            raise ConfigProblem(str(exc)) from None
    # NAMED IS REQUIRED, DEFAULT IS OPTIONAL. An owner who typed a path
    # and got silence would have a policy file that does nothing and no
    # way to tell; an owner who has never written one is not missing
    # anything.
    named = bool(args.policy)
    rules = RuleBook.from_toml(_policy_path(args),
                               required=named)
    if args.keep_unattended < 0:
        raise ConfigProblem("--keep-unattended is a number of days, 0 or more")
    samay = _samay(args.samay or os.environ.get("DVARA_SAMAY"))
    prahari, prahari_for = _prahari(
        getattr(args, "prahari", None) or os.environ.get("DVARA_PRAHARI"),
        getattr(args, "prahari_for", None) or os.environ.get("DVARA_PRAHARI_FOR"))
    sparsh = _sparsh(args.sparsh or os.environ.get("DVARA_SPARSH"))
    vidhi = _vidhi(getattr(args, "vidhi", None) or os.environ.get("DVARA_VIDHI"))
    memory = _memory(args.memory or os.environ.get("DVARA_MEMORY"))
    try:
        return Service(
            roster=Roster(Path(args.root)),
            actors=ActorBook.from_toml(Path(args.actors)),
            state=Path(args.state),
            policy=Policy(mode="yolo" if args.yolo else "ask", rules=rules),
            asks=desk,
            provider_name=args.provider,
            model=args.model,
            hold_for=args.hold_for,
            samay=samay,
            prahari=prahari,
            prahari_for=prahari_for,
            vidhi=vidhi,
            sparsh=sparsh,
            memory=memory,
            keep_unattended=args.keep_unattended * 86400,
            quiet_for=max(0.0, getattr(args, "quiet_for", 0.0)) * 60,
            check_every=max(0.0, getattr(args, "check_sign_ins", 0.0)) * 3600,
            ntfy=getattr(args, "ntfy", None) or os.environ.get("DVARA_NTFY") or None,
            ntfy_click=(getattr(args, "ntfy_click", None)
                        or os.environ.get("DVARA_NTFY_CLICK") or None),
            web=getattr(args, "web", False),
            owner=getattr(args, "owner", None) or os.environ.get("DVARA_OWNER") or None,
        )
    except ValueError as exc:
        raise ConfigProblem(str(exc)) from None


def _memory(named: str | None):
    """The owner's memory store, read now: a file that cannot be used
    stops the start, where the owner is looking (memory.py)."""
    if not named or not named.strip():
        return None
    from dvara.memory import MemoryProblem, Store

    try:
        return Store.load(Path(named).expanduser())
    except MemoryProblem as exc:
        raise ConfigProblem(str(exc)) from None


def _samay(asked: str | None) -> str | None:
    """The samay program to give people's turns, checked now. ASKED FOR
    OR OFF: unlike a session at a keyboard, a service does not switch on
    something that lets every person it serves spend the owner's
    allowance on a timer just because it was found on PATH. Asked for and
    not usable stops the start, where the owner is looking."""
    if not asked or asked.strip().lower() == "off":
        return None
    from yantra.samay_link import SamayLinkError, load, resolve_mode

    mode, path = resolve_mode(asked, "")
    try:
        found = load("on", path)
    except SamayLinkError as exc:
        raise ConfigProblem(f"--samay: {exc}") from None
    assert found is not None
    data, program = found
    if not os.environ.get("SAMAY_DVARA_URL"):
        print("dvara: schedules on, but SAMAY_DVARA_URL is not set here; Samay "
              "will refuse every schedule made through this service until it "
              "is", file=sys.stderr)
    print(f"dvara: schedules through samay {data.get('version')} ({program}); its "
          f"clock is {'running' if data.get('serving') else 'NOT running (samay serve)'}",
          file=sys.stderr)
    return program


def _prahari(asked: str | None, whose: str | None) -> tuple[str | None, tuple[str, ...]]:
    """The prahari program, and the people whose watches it keeps,
    checked now. ASKED FOR OR OFF, like Samay. EACH PERSON'S OWN ACCOUNTS:
    a watch's look comes back here as its person (``POST /call``), so a
    watch made by a guest reads the guest's mail, never the owner's.
    ``--prahari-for`` narrows it to the people named (a comma list); not
    given, everyone on the roster may make watches."""
    if not asked or asked.strip().lower() == "off":
        return None, ()
    names = tuple(n.strip() for n in (whose or "").split(",") if n.strip())
    from yantra.prahari_link import PrahariLinkError, load, resolve_mode

    mode, path = resolve_mode(asked, "")
    try:
        found = load("on", path)
    except PrahariLinkError as exc:
        raise ConfigProblem(f"--prahari: {exc}") from None
    assert found is not None
    data, program = found
    if not os.environ.get("PRAHARI_DVARA_URL"):
        print("dvara: watches on, but PRAHARI_DVARA_URL is not set here; Prahari "
              "will refuse a watch on this road until it is", file=sys.stderr)
    print(f"dvara: watches through prahari {data.get('version')} ({program}) for "
          f"{', '.join(names) or 'everyone'}; it is "
          f"{'watching' if data.get('serving') else 'NOT running (prahari serve)'}",
          file=sys.stderr)
    return program, names


def _vidhi(asked: str | None) -> str | None:
    """The vidhi program, checked now. ASKED FOR OR OFF, like Prahari: a
    routine runs as its person, through this door, so the owner turns it
    on. Vidhi not running yet is said, not refused: a run waits for it."""
    if not asked or asked.strip().lower() == "off":
        return None
    from yantra.vidhi_link import VidhiLinkError, load, resolve_mode

    mode, path = resolve_mode(asked, "")
    try:
        found = load("on", path)
    except VidhiLinkError as exc:
        raise ConfigProblem(f"--vidhi: {exc}") from None
    assert found is not None
    data, program = found
    print(f"dvara: routines through vidhi {data.get('version')} ({program}); it is "
          f"{'running' if data.get('serving') else 'NOT running (vidhi serve)'}",
          file=sys.stderr)
    return program


def _sparsh(asked: str | None) -> str | None:
    """The sparsh program for the phone's owner's turns, checked now.
    ASKED FOR OR OFF, like Samay. No phone attached yet is said, not
    refused: it can be plugged in later, and each turn asks again."""
    if not asked or asked.strip().lower() == "off":
        return None
    from yantra.sparsh_link import SparshLinkError, load, ready_phones, resolve_mode

    mode, path = resolve_mode(asked, "")
    try:
        found = load("on", path, need_phone=False)
    except SparshLinkError as exc:
        raise ConfigProblem(f"--sparsh: {exc}") from None
    assert found is not None
    data, program = found
    phones = ", ".join((f"{p['name']}: " if p.get("name") else "") + p.get("serial", "?")
                       for p in ready_phones(data)) or "none attached yet"
    print(f"dvara: the phone through sparsh {data.get('version')} ({program}); "
          f"phone: {phones}", file=sys.stderr)
    return program


def _keeps(args) -> int:
    """``dvara keeps``: the places a backup takes (keeps.py). Paths only,
    nothing opened: a running service's folder is left as it is."""
    import shutil

    from dvara.keeps import rehome, report

    if args.rehome:
        try:
            rows = rehome(*args.rehome, actors=Path(args.actors).expanduser(),
                          state=Path(args.state).expanduser(), policy=_policy_path(args),
                          setu=args.setu or shutil.which("setu"))
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json_out:
            print(json.dumps({"rehomed": rows}))
            return 0
        for row in rows:
            print(f"{row['file']}: " + (f"{row['paths']} path(s) moved under "
                                        f"{args.rehome[1]}" if "paths" in row
                                        else row["problem"]))
        if not rows:
            print(f"nothing under {args.rehome[0]} in Dvara's files")
        return 0
    said = report(Path(args.root).expanduser(), Path(args.actors).expanduser(),
                  Path(args.state).expanduser(), _policy_path(args))
    if args.json_out:
        print(json.dumps(said))
        return 0
    for place in said["keeps"]:
        print(f"{place['id']:<7} {place['path']}"
              + ("" if place["exists"] else "  (not there yet)"))
        print(f"        {place['what']}")
    return 0


def _policy_path(args) -> Path:
    """The rules: the file named, else policy.toml beside the actors file,
    so a page that writes it and the running service read the same one."""
    if args.policy:
        return Path(args.policy).expanduser()
    return Path(args.actors).expanduser().parent / DEFAULT_POLICY


def _household(args) -> int:
    """``dvara household``: what everyone's agents know (household.py),
    changed at this computer, as the owner."""
    from dvara import household

    house = household.Household(Path(args.state).expanduser())
    words = " ".join(args.words)
    try:
        if args.verb == "add":
            print(f"kept for everyone: {house.add(words, args.owner or 'owner').text}")
        elif args.verb == "forget":
            print(f"forgotten: {house.forget(words).text}")
        elif args.verb in ("yes", "no"):
            fact = house.take(words, keep=args.verb == "yes")
            print(f"{'kept' if args.verb == 'yes' else 'not kept'}: {fact.text}")
        else:
            print(household.listing(house, owner=True))
    except household.HouseholdProblem as exc:
        print(f"dvara household: {exc}", file=sys.stderr)
        return 2
    return 0


def _settings(args) -> int:
    """``dvara settings``: the owner's files, for a page (settings.py).
    JSON out; a refusal is {"ok": false, "error": ...} and exit 2."""
    from dvara import settings

    root, actors = Path(args.root).expanduser(), Path(args.actors).expanduser()
    policy = _policy_path(args)
    examples = Path(args.examples).expanduser() if args.examples else None
    try:
        if args.what == "show":
            out = settings.show(root=root, actors=actors, policy=policy, examples=examples,
                                state=Path(args.state).expanduser())
        elif args.what == "tool":
            from dvara import promoting

            if not (args.name and args.person and args.skill):
                raise ConfigProblem("tool needs the agent, --person and --skill")
            elif args.remove:
                out = {"untool": promoting.unmake_tool(
                    state=Path(args.state).expanduser(),
                    agent=settings._name(args.name, "an agent's"),
                    person=settings._name(args.person, "a person's"), skill=args.skill)}
            else:
                out = {"tool": promoting.make_tool(
                    root=root, state=Path(args.state).expanduser(),
                    agent=settings._name(args.name, "an agent's"),
                    person=settings._name(args.person, "a person's"),
                    skill=args.skill,
                    provider=args.provider, model=args.model)}
        else:
            body = sys.stdin.read()
            data = json.loads(body) if args.what != "text" and body.strip() else None
            if args.what == "household":
                from dvara import household

                house = household.Household(Path(args.state).expanduser())
                data = data or {}
                if "add" in data:
                    house.add(str(data["add"]), args.owner or "owner")
                elif "forget" in data:
                    house.forget(str(data["forget"]))
                elif "yes" in data or "no" in data:
                    house.take(str(data.get("yes", data.get("no"))), keep="yes" in data)
                out = {"household": settings.household(Path(args.state).expanduser())}
            elif args.what == "person":
                if args.remove:
                    settings.remove_person(actors, args.name)
                    out = {"removed": args.name}
                else:
                    out = {"person": settings.set_person(actors, args.name, data or {})}
            elif args.what == "rules":
                settings.set_rules(policy, list(data or []))
                out = {"rules": len(data or [])}
            elif args.what == "agent":
                if args.remove:
                    out = {"moved_to": str(settings.remove_agent(root, args.name))}
                elif args.from_example:
                    if examples is None:
                        raise ConfigProblem("--from-example needs --examples DIR")
                    settings.add_agent(root, args.name, examples / args.from_example)
                    out = {"added": args.name}
                else:
                    settings.set_agent(root, args.name, (data or {}).get("tables", {}),
                                       (data or {}).get("prompt"))
                    out = {"changed": args.name}
            else:
                kind = args.name
                if kind == "actors":
                    path = actors
                elif kind == "policy":
                    path = policy
                elif kind in ("agent", "prompt") and args.agent:
                    folder = root / settings._name(args.agent, "an agent's")
                    path = folder / "agent.toml"
                    if kind == "prompt":
                        meta = tomllib.loads(path.read_text(encoding="utf-8"))
                        path = folder / meta.get("agent", {}).get("prompt", "prompt.md")
                else:
                    raise ConfigProblem("text needs a kind: actors, policy, or agent / "
                                        "prompt with --agent NAME")
                settings.write_text(kind, path, body, root=root)
                out = {"written": str(path)}
    except (ConfigProblem, ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    print(json.dumps({"ok": True, **out}))
    return 0


def main(argv: list[str] | None = None) -> int:
    # the Yantra turns this starts say whose they are in the house's usage
    # file (Yantra's usage_log.py)
    os.environ.setdefault("YANTRA_USAGE_BY", "dvara")
    args = build_parser().parse_args(argv)
    # THE COMMAND CLAIMS, NOT THE SERVICE. A `Service` an embedder built
    # inside their own process is not a second dvara (claim.py), and the
    # local below is what HOLDS the claim: it has to stay referenced for
    # as long as the command runs, because closing the file releases the
    # lock and CPython closes it the moment nothing points at it.
    if args.command == "status":
        return _status(args)
    if args.command == "keeps":
        return _keeps(args)
    if args.command == "page":
        return _page(args)
    if args.command == "settings":
        return _settings(args)
    if args.command == "household":
        return _household(args)
    claim = None
    try:
        if args.command in CLAIMS:
            claim = Claim(Path(args.state))
            at = (f"http://{args.host}:{args.port}" if args.command == "serve"
                  else None)
            claim.take(f"dvara {args.command}", at=at,
                       rung=("yolo" if getattr(args, "yolo", False) else "ask")
                       if args.command == "serve" else None)
        if args.command == "serve":
            return _serve(args)
        service = _service(args)
    except ConfigProblem as exc:
        # The owner's own files are wrong. Loud, and never answered into
        # a channel -- this is the one human who can fix it.
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        if args.command == "serve" and claim is not None:
            claim.release()

    try:
        if args.command == "agents":
            return _agents(service)
        if args.command == "say":
            return _say(service, args)
        if args.command == "runs":
            return _runs(service, args)
        if args.command == "held":
            return _held(service, args)
        if args.command == "resume":
            return _resume(service, args)
        if args.command == "case":
            return _case(service, args)
        if args.command == "rules":
            return _rules(service, args)
        if args.command == "grants":
            return _grants(service, args)
        if args.command == "telegram":
            return _telegram(service, args)
    finally:
        service.close()
        if claim is not None:
            claim.release()
    return 2


def _page(args) -> int:
    """Never claims, as ``status`` does not: the page only reads."""
    from dvara.page import Api, PageServer, page_token

    state = Path(args.state).expanduser()
    try:
        # `dvara --samay PATH page` names the program schedules are read with
        samay = args.samay if args.samay not in (None, "on", "off") else None
        prahari = getattr(args, "prahari", None)
        prahari = prahari if prahari not in (None, "on", "off") else None
        api = Api(root=Path(args.root).expanduser(), actors=Path(args.actors).expanduser(),
                  state=state, owner=args.owner, samay=samay,
                  policy=_policy_path(args), prahari=prahari)
        server = PageServer(api, page_token(state), host=args.host, port=args.port)
    except (ConfigProblem, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"dvara's page for {args.owner}:\n  {server.page_url}\n"
          "(the part after # is its key: open it once, the page keeps it. Ctrl-C stops.)",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.httpd.server_close()
        api.close()
    return 0


def _status(args) -> int:
    """Never claims and never builds a Service: asking is not starting."""
    from dvara.status import lines, report

    data = report(root=Path(args.root), actors=Path(args.actors),
                  state=Path(args.state))
    if args.json_out:
        print(json.dumps(data))
    else:
        print("\n".join(lines(data)))
    return 0


def _agents(service: Service) -> int:
    names = service.roster.names()
    if not names:
        print(f"no agent packages in {service.roster.root}")
        return 1
    for name in names:
        spec = service.roster.spec(name)
        label = f"{name} {spec.version}" if spec.version else name
        print(f"{label:<28} {spec.description or ''}".rstrip())
    return 0


def _as_channel(spec: str | None) -> Channel | None:
    """``kind:id`` off the command line, or nothing.

    Split on the FIRST colon only: a channel kind is a token and cannot
    contain one, while plenty of channels name people with strings that
    can.
    """
    if spec is None:
        return None
    kind, sep, native = spec.partition(":")
    if not sep or not kind.strip() or not native.strip():
        raise ConfigProblem(
            f"--as wants KIND:ID, naming a channel identity from your "
            f"actors file (got {spec!r})")
    return Channel(kind=kind.strip(), id=native.strip())


async def _typed_line() -> str:
    """One line from stdin, ABANDONABLE when the question times out.

    ``asyncio.to_thread(input, ...)`` was the old answer and it had a cost
    recorded since note 02: a question that times out leaves a thread
    parked inside ``input()``, the default executor's threads are not
    daemons, and the interpreter joins them on the way out -- so the
    process sits there wanting a keypress nobody now has any reason to
    give it. The fix is not a bigger hammer on the thread; it is not
    using one.

    ``add_reader`` hands the descriptor to the event loop, which is what
    an event loop is for. Cancellation removes the reader and returns,
    leaving nothing behind at all. The tty is still in canonical mode, so
    it does the line editing and this gets a whole line on Enter, exactly
    as ``input`` did.

    Falls back to the thread wherever stdin cannot be watched -- a closed
    descriptor, a platform without ``add_reader`` -- because a front end
    that is the ONLY place a question could go must not stop asking.
    """
    loop = asyncio.get_running_loop()
    try:
        fileno = sys.stdin.fileno()
    except (OSError, ValueError):
        return await asyncio.to_thread(_blocking_line)
    answered: asyncio.Future[str] = loop.create_future()

    def readable() -> None:
        loop.remove_reader(fileno)
        if not answered.done():
            answered.set_result(_blocking_line())

    try:
        loop.add_reader(fileno, readable)
    except (NotImplementedError, OSError, ValueError):
        return await asyncio.to_thread(_blocking_line)
    try:
        return await answered
    finally:
        with contextlib.suppress(Exception):
            loop.remove_reader(fileno)


def _blocking_line() -> str:
    """One line, or "" at end of input. A closed pipe is not consent."""
    try:
        return sys.stdin.readline()
    except (EOFError, OSError, ValueError):
        return ""


def _ask_at_the_keyboard(desk: AskDesk):
    """Print the question, read the answer, hand it back to the desk.

    Never a blocking read on this loop: the turn that asked is suspended
    on it, and stopping it here would be exactly the failure the awaitable
    gate exists to avoid, reintroduced one layer up. And never a read that
    outlives the question -- see ``_typed_line``.

    ANYTHING THAT IS NOT YES IS NO. A stray newline, a closed pipe, a
    person who typed "maybe" -- none of those are consent, and the
    deadline is still running underneath in case nobody types at all.
    """
    async def notify(ask: Ask) -> None:
        print(f"\n{ask.agent} wants to run {ask.tool}:", file=sys.stderr)
        print(f"  {ask.summary}", file=sys.stderr)
        if ask.picture is not None:
            # a terminal can't show it: a file the person can open
            with tempfile.NamedTemporaryFile("wb", prefix="dvara-ask-", suffix=".png",
                                             delete=False) as shot:
                shot.write(ask.picture)
            print(f"  the phone's screen, what it would tap ringed: {shot.name}", file=sys.stderr)
        print("approve? [y/N] ", end="", file=sys.stderr, flush=True)
        typed = await _typed_line()
        # "terminal" is not a channel kind and never appears in
        # actors.toml -- it is where the answer came from, which is the
        # question the Run is recording. A person who approved something
        # at the keyboard was at the keyboard.
        desk.answer(ask.id, actor=ask.actor, via="terminal",
                    approve=typed.strip().lower() in ("y", "yes"))

    return notify


def _say(service: Service, args) -> int:
    if service.asks is not None:
        # The terminal is the channel. Attached here rather than in
        # `_service` because `serve` builds the same desk and must NOT
        # get this: there is nobody at that process's keyboard, and a
        # question printed to a log is a question nobody answers.
        service.asks.notify = _ask_at_the_keyboard(service.asks)

    try:
        via = _as_channel(args.as_channel)
    except ConfigProblem as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    later: list[str] = []

    async def told(actor: str, text: str) -> None:
        later.append(text)
    # A look back behind /new (notes/51) is printed under the reply here,
    # not sent to the person's chat, and waited for: the process ends.
    service.told_behind = told

    async def go():
        try:
            reply = await service.deliver(actor=args.actor, via=via,
                                          agent=args.agent,
                                          thread=args.thread, text=args.text,
                                          came_by="cli")
            print(reply.text, flush=True)
            await service.settle()
            return reply
        finally:
            await service.aclose()

    reply = asyncio.run(go())
    for text in later:
        print(f"\n{text}")
    for path in reply.files:
        # What a chat would attach (files.py); here, where it is.
        print(f"  file: {path}")
    if reply.held is not None:
        # The terminal's way to answer, which the reply itself leaves to
        # the channel (holds.waiting_text).
        print(f"\n  dvara resume {reply.held.id} --actor {reply.actor} "
              f"--approve   (or --refuse, or --call ID=yes|no|REASON)",
              file=sys.stderr)
    if reply.receipt:
        # Where a chat would put it, so `say` shows an owner what their
        # guest will actually see -- the same reason --as exists. The
        # banner below is the operator's view of the same turn and says
        # more; this is the person's.
        print(reply.receipt)
    if reply.kept:
        print(remembering.kept_line(list(reply.kept)))
    if reply.detail and not reply.ok and reply.held is None:
        # The owner is standing right here. A channel gets the polite
        # sentence; the person who can FIX it gets the reason, because a
        # misconfigured base URL that reports only "that went wrong at my
        # end" is a afternoon spent guessing.
        print(f"  {reply.detail}", file=sys.stderr)
    line = f"[{reply.stop_reason}"
    if reply.cost_usd is not None:
        line += f" · ${reply.cost_usd:.4f}"
    if reply.usage is not None:
        line += (f" · {reply.usage.input_tokens}in/"
                 f"{reply.usage.output_tokens}out")
    if reply.run_id:
        line += f" · run {reply.run_id}"
    print(f"{line}]", file=sys.stderr)
    # A turn that stopped to wait did what it was told to do; a script
    # checking the exit code should not read it as a failure.
    return 0 if reply.ok or reply.held is not None else 1


def _runs(service: Service, args) -> int:
    rows = service.runs.recent(actor=args.actor, agent=args.agent,
                               came_by=args.came_by, limit=args.limit)
    if not rows:
        print("no runs recorded yet")
        return 0
    # Newest first, so the run AFTER each one has already been printed:
    # a version that differs there is a package edited between the two,
    # under a conversation that was already going. The note therefore
    # hangs on the EARLIER of the pair and says "after this turn", which
    # is the direction a reader scanning down the page is travelling.
    previous = {}
    for run in rows:
        cost = f"${run.cost_usd:.4f}" if run.cost_usd is not None else "unpriced"
        stamp = run.started_at.strftime("%Y-%m-%d %H:%M")
        print(f"{stamp}  {run.came_by or '-':<8}  {run.actor}/{run.agent}  "
              f"{run.stop_reason:<14} {cost:>9}  {run.message[:48]!r}")
        if run.resumes:
            # Two rows, one piece of work: the answer an hour later is
            # its own turn, and this is the thread back (notes/16).
            print(f"{'':<18}resumes {run.resumes}")
        key = (run.actor, run.agent, run.thread)
        was = previous.get(key)
        if was is not None and was != run.agent_version:
            # A PACKAGE EDITED ON DISK TAKES EFFECT ON THE NEXT TURN --
            # desirable when you are fixing a prompt, alarming when a
            # conversation changes personality mid-sentence, and invisible
            # until somebody writes it down (notes/10).
            print(f"{'':<18}{run.agent} changed after this turn: "
                  f"{run.agent_version or '?'} -> {was or '?'}")
        previous[key] = run.agent_version
        if run.tools:
            # The shape of the turn, on one line, with the refused calls
            # marked. This is the line an owner scans for "what has it
            # been TRYING to do", which the verdict above never said.
            path = " -> ".join(
                _step(step) for step in run.tools)
            where = (f"  [answered from {', '.join(run.answered_from)}]"
                     if run.answered_from else "")
            # How long a person was kept on the hook (notes/15) -- only
            # when somebody was, which is the turn the owner wants to see.
            waited = (f"  [waited {patience.duration(run.waited_seconds)}]"
                      if run.waited_seconds and run.waited_seconds >= 0.5
                      else "")
            print(f"{'':<18}{path}{where}{waited}")
        if run.detail and not run.ok and run.stop_reason != "held":
            # Why it went wrong, where the owner is already looking. The
            # store has carried this since the first commit; not printing
            # it made the ledger a list of shrugs.
            print(f"{'':<18}{run.detail}")
    return 0


def _held(service: Service, args) -> int:
    """What is waiting for an answer, oldest first, and how old it is."""
    holds = service.holds.pending(args.actor)
    if not holds:
        print("nothing is waiting for an answer")
        return 0
    for hold in holds:
        print(f"{hold.id}  {hold.actor}/{hold.agent}  thread {hold.thread}  "
              f"run {hold.run_id}")
        for call in hold.calls:
            print(f"    {call.call_id}  {call.tool}: {call.summary}")
        print(f"    {age_text(hold)}")
    return 0


def _answers(service: Service, args) -> dict[str, bool | str]:
    """The command line's verdicts, as one answer per waiting call.

    A call with no answer is left out rather than guessed at, and the
    service refuses the whole set before anything runs -- which is the
    point of saying nothing: approving what nobody named would be the one
    wrong default.
    """
    hold = service.holds.get(args.hold)
    ids = [c.call_id for c in hold.calls] if hold is not None else []
    answers: dict[str, bool | str] = {}
    if args.approve:
        answers = dict.fromkeys(ids, True)
    elif args.refuse is not None:
        answers = dict.fromkeys(ids, args.refuse or False)
    for spec in args.call:
        call_id, sep, said = spec.partition("=")
        if not sep or not call_id.strip():
            raise ConfigProblem(f"--call wants ID=yes|no|REASON (got {spec!r})")
        word = said.strip()
        answers[call_id.strip()] = (True if word.lower() == "yes" else
                                    False if word.lower() in ("no", "")
                                    else word)
    return answers


def _resume(service: Service, args) -> int:
    if service.asks is not None:
        # A resumed turn may ask something new, and the person answering
        # is at this keyboard -- the same reason `say` does this.
        service.asks.notify = _ask_at_the_keyboard(service.asks)
    try:
        answers = _answers(service, args)
    except ConfigProblem as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    hold = service.holds.get(args.hold)
    if hold is not None:
        print(age_text(hold), file=sys.stderr)

    async def go():
        try:
            return await service.resume(args.hold, actor=args.actor,
                                        answers=answers, door="terminal")
        finally:
            await service.aclose()

    try:
        reply = asyncio.run(go())
    except Refused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(reply.text)
    if reply.receipt:
        print(reply.receipt)
    if reply.kept:
        print(remembering.kept_line(list(reply.kept)))
    tail = f"[{reply.stop_reason}"
    if reply.cost_usd is not None:
        tail += f" · ${reply.cost_usd:.4f}"
    if reply.run_id:
        tail += f" · run {reply.run_id}"
    print(f"{tail}]", file=sys.stderr)
    return 0 if reply.ok or reply.held is not None else 1


def _rules(service: Service, args) -> int:
    """Each standing answer, and how many calls it has settled.

    THE ONES THAT HAVE NEVER FIRED ARE THE POINT. A rule that is doing
    work shows up as a question you stopped being asked, which is a thing
    you notice; a rule that has never matched anything shows up as
    nothing at all, and lives in the file forever looking like policy.

    A rule is counted by an id hashed from what it SAYS, so editing one
    starts its count over. That is correct -- you changed the standing
    answer, and the old one's history is not this one's -- and it is said
    out loud below, because a zero beside a rule you have had for a year
    is otherwise alarming.
    """
    book = service.policy.rules
    if not len(book):
        where = book.source or "no policy file"
        print(f"no standing rules ({where}). Every call that could change "
              f"something is decided by the rung alone.")
        return 0
    since = None
    if args.days > 0:
        since = datetime.now(UTC) - timedelta(days=args.days)
    counts = service.runs.rule_counts(since)

    window = f"the last {args.days} days" if since else "all recorded runs"
    print(f"{book.source}  ·  {len(book)} rule(s)  ·  calls settled over "
          f"{window}")
    for rule in book:
        target = ", ".join(f"{name}={'|'.join(alts)}"
                           for name, alts in sorted(rule.args.items()))
        wrote = f"{rule.tool} {target}".strip()
        count = counts.get(rule.id, 0)
        settled = f"{count:>5}" if count else "    ·"
        print(f"  {settled}  {rule.verdict:<6} {wrote}")
    if any(counts.get(rule.id, 0) == 0 for rule in book):
        print()
        print("  ·  = never matched a call in this window. A rule you "
              "edited starts over: the count follows what a rule SAYS, "
              "not where it sits in the file.")
    return 0


def _grants(service: Service, args) -> int:
    """Every standing yes, read from where each one lives (grants.py).

    The house's rung is the RUNNING service's, from its claim -- this
    command's own ``--yolo`` says nothing about the door answering
    people."""
    from dvara import grants
    from dvara.claim import holder

    held = holder(service.state) or {}
    data = grants.report(book=service.actors, rules=service.policy.rules,
                         roster=service.roster, runs=service.runs,
                         house_rung=held.get("rung"), owner=service.owner,
                         serving=held.get("command") == "dvara serve",
                         samay=service.samay, prahari=service.prahari, days=args.days)
    if args.json_out:
        print(json.dumps(data, indent=2))
    else:
        print("\n".join(grants.lines(data)))
    return 0


def _step(step) -> str:
    """One tool call, and what settled it, in as few characters as it takes.

    The decision is shown only when there WAS one. Most calls are allowed
    by the rung, and writing "(rung)" beside nine of every ten would bury
    the one that says a person was woken up at two in the morning.
    """
    if step.ran:
        name = step.name
    elif step.refusal == "held":
        name = f"{step.name}(held)"
    else:
        name = f"{step.name}(refused)"
    if step.decided_by is None:
        return name
    return f"{name}[{step.decided_by}]"


def _case(service: Service, args) -> int:
    """A recorded run -> a case its package's gate will run from now on.

    Printed by default. ``--write`` is a flag somebody has to type,
    because the alternative is a service that edits the folder its owner
    reviews and commits, which is the one thing note 01 would not let a
    running agent do (cases.py).
    """
    run = service.runs.get(args.run)
    if run is None:
        print(f"error: no run matching {args.run!r} (a prefix works, if it "
              f"picks out exactly one)", file=sys.stderr)
        return 1
    try:
        case = case_from_run(run, because=args.because)
        if not args.write:
            print(render_case(case), end="")
            # To stderr, so the block above stays pasteable.
            print(f"\n# from run {run.id} against {run.agent}. Read it "
                  f"before you commit it: the message is somebody's own "
                  f"words.", file=sys.stderr)
            advisory = unasserted(run)
            if advisory:
                print(f"# {advisory}", file=sys.stderr)
            return 0
        path = append(service.roster.path(run.agent), case)
    except Refused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"{path}: added {case.id}")
    print(f"  run it with: yantra --agent {service.roster.path(run.agent)} "
          f"--eval --case '{case.id}'")
    return 0


def _bot(service: Service, args) -> TelegramBot:
    """One bot, from the environment and the flags, for either command.

    THE TOKEN IS NOT A FLAG. A bot token is a credential, and a
    credential on a command line is in the shell history and in every
    `ps` on the box. Missing is a ``ConfigProblem`` rather than a printed
    line, so `serve --telegram` and `telegram` refuse it identically.
    """
    token = os.environ.get("TELEGRAM_TOKEN", "")
    if not token:
        raise ConfigProblem(
            "$TELEGRAM_TOKEN is not set. BotFather gives you one per bot; "
            "it belongs in the environment, never on a command line")
    return TelegramBot(service, token=token,
                       agent=getattr(args, "telegram", None) or args.agent,
                       catch_up=args.catch_up,
                       poll_seconds=getattr(args, "poll_seconds",
                                            POLL_SECONDS))


def _telegram(service: Service, args) -> int:
    """Long-poll Telegram, in this process, as a client of this service.

    IN PROCESS, NOT OVER HTTP, and that is the whole reason this is a
    subcommand rather than a script in a README. A bot that talked to
    ``dvara serve`` would have to find a pending question by polling
    ``GET /asks``, so a "may I run this?" would sit for up to one poll
    interval while its own deadline ran down. Here it registers a route
    on the desk and the question is pushed the instant it is raised. The
    HTTP surface remains exactly what it was: the way in for an adapter
    that is NOT in this process.

    THE TOKEN IS NOT A FLAG. A bot token is a credential, and a
    credential on a command line is in the shell history and in every
    `ps` on the box.
    """
    try:
        bot = _bot(service, args)
    except (ConfigProblem, Refused) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    async def go():
        chores = asyncio.ensure_future(service.chores())
        try:
            await bot.run()
        finally:
            chores.cancel()
            await service.aclose()

    try:
        asyncio.run(go())
    except KeyboardInterrupt:
        # Ctrl-C is how a bot is stopped, so it is an exit and not a
        # traceback. `run` has already cancelled the turns in flight and
        # each of them recorded itself on the way out.
        return 0
    except ConfigProblem as exc:
        # A bad token, or a second poller on the same one. Loud, and
        # never answered into a chat: this is the owner's to fix.
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def _serve(args) -> int:
    """The HTTP surface, and optionally a bot on the same event loop.

    ONE PROCESS, BOTH JOBS. `dvara serve` and `dvara telegram` may not
    share a state directory -- the lock that serializes two messages in
    one conversation and the queue of questions waiting for a person both
    live in memory (claim.py) -- so `--telegram` is not a shortcut, it is
    the only way to have a bot and an HTTP surface at once.
    """
    token = os.environ.get("DVARA_TOKEN", "")
    try:
        service = _service(args)
        bot = _bot(service, args) if args.telegram else None
        from dvara.http import create_app
        app = create_app(service, token=token,
                         alongside=bot.run if bot is not None else None)
    except (ConfigProblem, Refused) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ImportError:
        print("error: the HTTP surface needs the http extra "
              "(uv sync --extra http)", file=sys.stderr)
        return 2

    import uvicorn

    also = f" · telegram → {args.telegram}" if bot is not None else ""
    print(f"dvara · {len(service.roster.names())} agent(s) · "
          f"{len(service.actors)} actor(s) · "
          f"http://{args.host}:{args.port}{also}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0
