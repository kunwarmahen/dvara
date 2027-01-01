# dvara — the tutorial

> Written for someone who wants to put agents behind a door: what dvara
> does, in what order the pieces make sense, and what to type to see each
> one working. Every step names the note that argues the design.
>
> dvara is built on [Yantra](https://github.com/kunwarmahen/yantra). An
> agent here is a Yantra package — a directory with an `agent.toml` — and
> everything about the agent itself (tools, skills, permission modes,
> packages, evals) is in [Yantra's tutorial](https://github.com/kunwarmahen/yantra/blob/main/TUTORIAL.md). This one starts where
> that one ends.

Yantra ends at a keyboard. You run `yantra --agent ./researcher`, you talk
to it, you close the laptop and it is gone — and the whole framework
quietly assumes exactly that: one person, present and trusted, one
conversation, one process that dies when they walk away.

dvara is what happens when you take those assumptions away one at a time.

```
                 ┌──────────────┐
  Telegram ──┐   │              │   ┌─ greeter/      (agent.toml)
  HTTP ──────┼──▶│    dvara     │──▶├─ researcher/   (agent.toml)
  your CLI ──┘   │              │   └─ ops/          (agent.toml)
                 └──────┬───────┘
                        │  actors.toml · sessions · runs · workspaces
```

## 0 · Ten minutes, before you read anything

```bash
uv sync
dvara --root examples/agents --actors examples/actors.toml agents

dvara --root examples/agents --actors examples/actors.toml \
      --provider ollama --model qwen3.8 \
      say --actor guest --agent greeter --thread demo "who are you, in one sentence?"

dvara --root examples/agents --actors examples/actors.toml \
      --provider ollama --model qwen3.8 \
      say --actor guest --agent greeter --thread demo "what did I just ask you?"
```

Two separate invocations, no process shared between them, and the second
one remembers. Then try three things that should fail, and read the
sentence each one gives you:

```bash
# ... --actor stranger ...            not on the list
# ... --actor guest --agent scribe "write hello into hello.txt"
#                                     refused: nobody available to ask
# ... --ask --actor owner --agent scribe "write hello into hello.txt"
#                                     a question, at your keyboard
dvara --root examples/agents --actors examples/actors.toml runs
```

## 1 · Setup and a first turn

```bash
cd ../dvara
uv sync                          # dvara + Yantra from the checkout next door
cp .env.example .env
```

Add `--extra browse` to `uv sync` if an agent will read Amazon or X
through a browser (section 16).

An owner needs two things: a directory of agent packages, and a file of
people.

```bash
# what this service can offer
dvara --root examples/agents --actors examples/actors.toml agents

# one turn, in process -- no HTTP, no bot token
dvara --root examples/agents --actors examples/actors.toml \
      --provider ollama --model qwen3.8-64k:latest \
      say --actor guest --agent greeter "who are you, in one sentence?"

# what it has been doing
dvara --root examples/agents --actors examples/actors.toml runs
```

`--root`, `--actors` and `--state` also read `$DVARA_ROOT`,
`$DVARA_ACTORS` and `$DVARA_STATE`, so the rest of this act drops them.

`dvara say` exists for a reason worth stating: it drives the service
**directly, in process**, with no HTTP and no channel. It is how you
rehearse a package against a local model before any bot token exists, and
it is how every receipt in the dvara notes was produced.

## 2 · The three nouns

A terminal never had to answer these. A service answers all three before
a single token is spent.

**Actor** — who is talking. **Agent** — which package. **Thread** — which
conversation.

```
session key = (actor, agent, thread)      →      mahen/greeter/chat-42
```

Not `(actor, thread)`. If two people use the same chat id with two
different agents, `(actor, thread)` gives them one shared history and the
agents start reading each other's mail. Fixing that later is a migration;
getting it right on day one is a tuple.

Each part is percent-escaped before it is joined, and that is not
decoration: join them raw and an actor named `a/b` in thread `c` produces
the same key as actor `a` in thread `b/c` — one person's conversation
opening inside another's because of how they happened to be named. It
stays readable rather than hashed on purpose, so
`select distinct session_id from checkpoints` answers your question
without a decoder ring. The same escaping names the folder an agent works in,
one per person per agent, and the dot segments (`..`) are neutralised
explicitly, because `quote()` leaves a dot alone and a folder that becomes
its own parent is a bad afternoon.

## 3 · An actor is assigned, never asserted

This is the sentence the whole security posture hangs on. Nothing arriving
from outside gets to say who it is. The owner writes a file — and it holds
no secrets, so it is a thing you commit:

```toml
[actor.owner]
# no keys at all: every agent in the roster, no ceilings, and this is
# somebody the service may wake up to approve a tool call

[actor.guest]
agents           = ["greeter"]     # a COMPLETE whitelist; omit for all
max_usd_per_turn = 0.02
max_usd_per_day  = 0.10
permissions      = "read_only"     # served, but never asked to approve
```

An identity with no name here is not served, and learns nothing about who
else exists:

```
$ dvara say --actor stranger --agent greeter "hello"
you are not on this service's list of people
[refused]
```

`agents` follows the convention `tools.allow` already set in Yantra:
absent means everything, a list is a complete whitelist, and an empty list
is an error rather than a silent "this person may reach nothing" — an
empty allowlist is far likelier to be a typo than a decision. Unknown keys
are errors too:

```
error: ~/dvara/actors.toml: [actor.guest] has unknown key(s) max_usd_per_dayz;
known: agents, approver, channel, connectors, hours, max_turns_per_day,
max_usd_per_day, max_usd_per_turn, max_wait_per_day, permissions, phone, phones,
receipt, role, setu, setu_accounts, setu_manage, speak, trusted, voice, zone
```

A misspelled ceiling that quietly means "no ceiling" is exactly the
failure a ceiling exists to prevent.

### An actor is a person, not a seat

The same file says where a person can be *reached*, which is the half
that lets a bot be a client of this rather than a second roster:

```toml
[[actor.owner.channel]]
kind = "telegram"
id   = 8675309       # a number is fine; stored and compared as text
```

A channel adapter does not carry its own `{chat_id: actor}` table — it
hands over the identity it has, and this file says whose it is. That is
the same sentence as the section title, extended one step: half an
assignment living in a bot's environment is half an assignment nobody
diffs.

The argument for one actor instead of two is not the tidiness. Write the
same person down twice — `mahen` and `mahen_tg` — and their
`max_usd_per_day = 2.00` is now **$4.00**, because the allowance is a sum
over runs keyed by actor id. A ceiling that doubles when you install a
bot is not a ceiling. The pending-questions queue and the agent whitelist
split the same way, and neither is as bad as that.

So: one person, one allowance, one queue, several doors — and a question
raised anywhere is delivered to every channel they hold, answerable from
any of them. dvara checks that a `(kind, id)` pair belongs to at most one
actor, and otherwise never branches on which channel `kind` names.

```bash
dvara say --as telegram:8675309 --agent greeter "who are you?"
```

One thing joining the actor *creates*, rather than fixes: two channels
whose thread ids collide would now share a conversation, where before it
was the differing actor ids keeping them apart — by accident. A turn that
arrives through a channel is keyed under `kind:thread`, so they stay two
conversations, and keys made by naming an actor directly are untouched.

### What follows the answer

```toml
receipt = "cost"        # $0.0013 under each answer
receipt = "remaining"   # $0.0489 left today
```

Absent — the default — is silence. Two words rather than one boolean,
because **two readers want two different numbers.** An owner is watching
a bill accumulate and wants what the turn cost. A guest has no bill, only
an allowance, and the one figure they can act on is what is *left* of it:
told `$0.0013`, they would have to know their ceiling and their spend and
subtract. That is [Yantra's note 43](https://github.com/kunwarmahen/yantra/blob/main/notes/43-a-bar-and-a-deadline.md)'s "what is
left, not what is spent", arriving one layer up.

Two rules fall out. Under a provider that bills nothing, both render
nothing — half this book's readers run Ollama, where a receipt is a meter
that cannot move. And a hosted model with no list price renders
`unpriced` rather than `$0.00`, because an owner who asked for a receipt
asked to watch a bill, and a zero there is a guess wearing a number's
clothes.

One more line can follow an answer, with no setting. When the house has
a model standing by (Yantra's `YANTRA_FALLBACK`) and the usual one didn't
answer, the reply ends *↪ qwen3.8-64k:latest (ollama) didn't answer
(nothing is listening there), so gemma4:12b … answered*: whose words
these are is the person's to know. With no standby, a turn whose model is
down is answered *The model didn't answer …, so nothing was done* rather
than *that went wrong at my end* (Yantra's notes/159). Either way the
turn's model use is one line in the house's usage file, with the person's
id and never their words (Yantra's notes/160).

The line is a separate field, never appended to the reply text: `run.reply`
is the archive of what the agent *said*, and a channel gets to pick how a
footer looks in its own medium.

## 4 · Agents are named, never pathed

[Yantra's Act III](https://github.com/kunwarmahen/yantra/blob/main/TUTORIAL.md) said it in passing and this is where it is load-bearing: **loading
a package runs its Python.** That is fine for a package you chose. It stops
being fine the instant a package path could come from a message.

So dvara resolves agents by NAME, from one directory the owner controls,
and a name has to survive three checks: it matches a conservative pattern
(rejecting `..`, `/etc/passwd`, `~`, hidden directories, anything with a
newline in it), it joins to the root, and — after `resolve()` — it is
still inside that root. The third check is the one a pattern cannot make:
a symlink is a path that lies about where it goes.

The property that makes a roster safe to *list* at all belongs to Yantra:
`load_package` imports nothing. Code runs later, in `spec.build_async()`,
at the moment a request actually reached an agent. There is a test with a
package whose `tools/boom.py` raises on import; listing the roster and
reading its manifest both leave it sleeping.

Two more rules from the same family:

* **dvara never parses `agent.toml`.** It calls Yantra's `load_package`.
  One parser, in the framework, with the tests.
* **Nothing here is sandboxed by pretending.** Yantra's sandbox confines
  an agent's tool *calls*; it has nothing to say about a package's
  import-time side effects, and this service does not imply otherwise.

## 5 · Two ceilings, and a refusal to build a second meter

Yantra meters one turn. A service has to answer a different question: what
may *this person* spend, today, across every turn they have had?

| | |
|---|---|
| package | `max_usd_per_turn` — what the author thinks a task costs |
| actor | `max_usd_per_turn` — what the owner lets this person spend |
| today | `max_usd_per_day` minus what they have already spent |

The design decision is a refusal. **dvara does not build a second meter.**
It takes the minimum of whichever are set, hands that one number to
Yantra's existing `Budget`, and inherits the whole apparatus — the mid-turn
stop, the warning, and the shared meter that stops a sub-agent from
clearing its parent's spend. A daily allowance is therefore enforced by a
per-turn ceiling that shrinks as the day is spent. That is a strange
sentence and a correct design: every extra meter is another place the
arithmetic can disagree with itself, and the first place it would disagree
is sub-agents.

Live, against a local `qwen3.8-64k:latest` on Ollama, priced against
itself through `$YANTRA_PRICES` so a ceiling could be rehearsed without an
account with a card behind it:

```
$ dvara say --actor guest --agent greeter --thread money "hello"
Hello, come on in.
[end_turn · $0.0468 · 76in/41out · run c4a882d657b6]

$ dvara say --actor guest --agent greeter --thread money "and again?"
Well, hello again, friend.
[end_turn · $0.0584 · 99in/47out · run fe4843a1a381]

$ dvara say --actor guest --agent greeter --thread money "one more?"
your daily allowance is spent; it comes back at 00:00 UTC on 16 Sep
[refused · run 28bfabe88231]

$ dvara say --actor owner --agent greeter --thread money "still open?"
Yes, I'm still here—what can I help you with?
[end_turn · $0.0660 · 78in/87out · run 46add8708249]
```

Two turns came to $0.1052 against a $0.10 allowance; the third never
reached the model, and the owner — who has no allowance — was unaffected.
The day boundary is the UTC calendar day rather than a rolling 24 hours,
because the person you have just cut off needs a time they can plan
around.

**The tradeoff, named.** Look again at that first turn: $0.0468 against
the guest's $0.02 per-turn ceiling. It ran anyway. A per-turn meter can
only bite *between* model calls — there is nothing to weigh before the
first one — so a single expensive call always gets through. The daily
allowance is what makes that bounded rather than infinite, and it is the
honest reason a service needs both numbers.

## 6 · Three rungs, and the tightest wins

Yantra has two permission modes. Once "ask" can actually reach a person,
two is not enough — an owner needs to say *do not wake me up for this one*
about a guest without saying it about themselves. So the ladder grows a
rung at the bottom:

```
read_only  <  ask  <  yolo
```

and three parties each name one:

| who | where | what it means |
|---|---|---|
| the package | `[permissions] mode` in `agent.toml` | what the author thinks this agent needs |
| the owner | `Policy(mode=...)`, or `--yolo` | what this machine allows at all |
| the actor | `permissions` in `actors.toml` | what this person may be asked to approve |

The composition is a minimum, not a paragraph of if-statements:

```python
mode = stricter(package, owner, actor)
```

which makes *tighten, never loosen* a property of the arithmetic rather
than a promise in a comment. Write `permissions = "yolo"` beside a guest's
name and it grants them nothing at all. An unrecognised mode ranks below
every real rung, so a typo and a mode from a future version of the format
both fail closed.

**One call no rung or rule answers.** A tool that spends, and any change
made after the turn read text nobody in the house wrote (an email, a
page, whatever a connection returned), asks every time: the card starts
*Asked because this turn read text you didn't write (an email from …)*.
Neither the yolo rung nor an `allow` rule in `policy.toml` covers it.
With somebody to ask it's a question, and with nobody it's refused, and
the model is told not to act on that text ([notes/58](notes/58-outside-text-asks.md);
Yantra's notes/142). A look (`web_fetch`, `browser_open`) after such a
read asks too when its address isn't one the turn already had, and a
refusal names the address (Yantra's notes/158).

Two things keep that from becoming a question on every step
([notes/72](notes/72-asked-less-not-never.md)). Such a card has a third
button, **approve all for this task**: one yes, and the rest of that
task's after-reading questions run, unless the agent reads something new
(a purchase is still asked every time). And a person's `trusted = [...]`
in `actors.toml` names servers whose answers are their own words, such as
`samay` or `homeassistant-home`; reading those asks nothing new. The
names must be exact: the part between `mcp__` and the next `__` in a
tool's full name, as `/steps` shows it. `homeassistant` alone matches
nothing, quietly. A change to `actors.toml` counts from the next
message.

If *everything* is asked, look at how Dvara was started. The owner's half
of yolo is `--yolo` on the command line, and with `--ask` alone every
change is a question, whatever `actors.toml` and the package say.
Sarathi's *Let "Never asked" work* switch adds it, once Dvara is started
again (Sarathi's **Apply**); saving the switch alone changes nothing yet.

**Two kinds of silence**, and this is the part that took a rewrite:

* **An actor who names no mode has no opinion** and drops out of the
  comparison entirely — exactly how `max_usd_per_turn` composes in the
  same file. The alternative would have quietly broken `--yolo` for every
  actor nobody had edited.
* **A package that names no mode is treated as naming the tightest.** An
  author who ships code and leaves `[permissions]` out has not asked to be
  escalated for, and a service escalating on their behalf would be putting
  a stranger's tool call in front of a person on no authority at all.

## 7 · Escalation — a route, not a setting

With nobody attached, a service refuses anything that could change
something and tells the model why. That is the right default at three in
the morning and infuriating at three in the afternoon, when you are
holding your phone and would happily have said yes.

The obvious fix is obviously wrong. A gate that blocks until you answer
does not block *you* — it blocks the event loop, and one person's
unanswered question becomes an outage for everybody else. That is the seam
Yantra had to grow first ([Yantra's tutorial, §16](https://github.com/kunwarmahen/yantra/blob/main/TUTORIAL.md)), and this is what is built on it.

The switch is not a setting. It is an **ask desk**: somewhere a question
can be put, and somewhere an answer can land.

```python
from dvara import AskDesk, Service

service = Service(roster=..., actors=..., state=...,
                  asks=AskDesk(timeout=120, notify=send_it_to_them))
```

With a desk, `mode = "ask"` means ask: the turn suspends — it does not
block, so every other conversation keeps running — until a person answers
or the deadline passes. With no desk it means read-only tools only, which
is exactly how the service behaved before any of this existed. **The
absence of a route is not a hang and not an approval.** It is a denial
that says nobody could be asked, which is a fact the model can act on.

**Three refusals, three sentences**, because they call for three different
next moves:

* **They said no.** Somebody was asked and answered. Do not re-run this
  call; a different approach may be worth proposing.
* **Nobody answered.** The deadline passed. This is silence, not a
  refusal — try again later.
* **Nobody could be reached.** The notifier raised: the bot is down, the
  token expired. Asking again will not help. (And a delivery that fails is
  a denial *immediately*, not after the deadline — if the question never
  left the building, the two minutes that follow are two minutes of
  nothing.)

### The terminal is a channel

There is no bot yet, and there does not need to be one. A front end
supplies a way to put the question and a way to take the answer; a
terminal has both.

```bash
dvara --root examples/agents --actors examples/actors.toml \
      --provider ollama --model qwen3.8-64k:latest \
      --ask say --actor owner --agent scribe \
      "write a two-line haiku about doors into haiku.txt"
```

Live, against a local `qwen3.8-64k:latest`. Approved:

```
scribe wants to run write_file:
  NEW FILE haiku.txt (1 lines)
approve? [y/N] [end_turn · $0.0000 · 2065in/961out · run 1bf114e57ff4]
Done — here's the two-line haiku in `haiku.txt`:

> The wooden door stands (5)
> and whispers of rooms gone by (7)
```

The same question, refused:

```
scribe wants to run write_file:
  NEW FILE hello.txt (1 lines)
approve? [y/N] [end_turn · $0.0000 · 1229in/192out · run c5f9066eadcd]
That write was refused because you (the owner) were asked and said no —
so I've left `hello.txt` unwritten and won't retry that call. If you'd
like it done a different way (different filename, different content, or
somewhere else), just let me know and I'm happy to propose that instead.
```

Two things there were the point of the sentence the gate wrote: the model
named *who* refused, and it did not retry — it offered a different
approach, which is what a model does when it knows a reachable person said
no rather than that it is shouting into an empty room.

With nobody at the keyboard and an eight-second deadline, the model can
tell silence apart from refusal:

```
The write attempt timed out — nobody confirmed it, so hello.txt doesn't
exist yet. Just let me know when you're back and I'll write it.
```

And a guest with `permissions = "read_only"` beside their name never
generates a question at all. No prompt is printed, because nobody was
asked.

### Two rules about answers

**Only the person it was put to.** A question id is unguessable, and
answering it still requires naming the actor it was put to. Either check
alone is weaker than it looks — ids travel out through a channel and can
be forwarded; an actor id is a name off a roster anyone can type. Together,
a leaked question is useless to whoever it leaked to. A wrong answer
resolves nothing; the question stays standing.

**Answers do not arrive as messages.** A turn holds its conversation's
lock while it waits, so typing "yes" into the chat queues up *behind the
very turn it was meant to release* — and sits there until the deadline
passes, at which point the turn is refused for silence and *then* your
"yes" is delivered to a model with no idea what it refers to. Answers come
through the desk, or through `POST /asks/{id}`. An approval is a decision
about a call already in flight, not a sentence for the model to read.

Questions live in memory and die with the process, on purpose: a pending
question is a promise that a turn is still standing there waiting, and no
turn survives a restart. A persisted question would outlive the only thing
that could act on it.

**Unless you tell silence to wait.** Start the service with
`--ask --on-timeout hold` and an unanswered question stops the turn
instead of refusing the call. Nothing after it runs, and the turn waits,
for up to a day, for you to come back. This is the same hold the browser
has above, and it *can* survive a restart, because Yantra saves it
inside the conversation. A service keeps a list of them:

```
$ dvara held
VamBTs5Z_X3GzDPNY6UYeQ  owner/scribe  thread cli  run efa292db101a
    call_fq5canuu  write_file: NEW FILE a.txt (1 lines)
    call_b6dmlw42  write_file: NEW FILE b.txt (1 lines)
    held 30s ago. What you approve runs against things as they are now, not as they were then.

$ dvara resume VamBTs5Z_X3GzDPNY6UYeQ --actor owner \
      --call call_fq5canuu=yes --call "call_b6dmlw42=leave b.txt alone"
```

In a chat, the reply that says the turn is waiting has two buttons under
it, **approve all** and **refuse all**, and pressing one carries the turn
on. Only the person the turn ran as can answer it. Sending a new message
instead means "never mind", and the waiting calls are set aside.

## 8 · What a service does that a session never had to

* **A fresh agent per turn**, not a pool of warm ones. Warm agents buy
  latency and cost three things: memory that grows with every actor who
  ever said hello, a spec that goes stale the moment you edit a package,
  and a crash that loses history nobody wrote down. Rebuilding is also the
  only version where a restart is a non-event.
* **One provider, held.** The opposite decision for the opposite reason:
  constructing a provider opens two httpx connection pools, so resolving
  one per turn would leak pools for as long as the process lived.
* **History is restored; identity is rebuilt.** This is `history_only=True`
  from [Yantra's §19](https://github.com/kunwarmahen/yantra/blob/main/TUTORIAL.md) doing its job. What comes out of the store is the conversation.
  Everything else comes out of the package — so a prompt you fixed this
  morning takes effect this afternoon.
* **One lock per conversation.** Two messages in one thread serialize.
  Interleaving them would put two user messages into one history with a
  single assistant reply between them.
* **An agent writes in a workspace, not in its package.** The package
  directory is read-only input; each person gets a folder per agent under
  the service's state, shared by all their conversations with it, so a
  file a schedule wrote is one their chat can read
  ([note 25](notes/25-the-persons-folder.md)). They can have a file
  from it sent to them: `/files` lists it, `/file NAME` sends one, on
  Telegram as a document (the original), and no agent is involved. A
  picture the agent or a schedule sends arrives as a photo you see in
  the chat ([note 69](notes/69-a-picture-and-a-pdf.md)). The other way, a
  photo or file they send lands in the folder under `from-you/` and the
  agent is told ([note 44](notes/44-what-they-send.md)). An agent that lists
  `send_file` can send one too, asked like any write
  ([note 26](notes/26-the-file-itself.md)) -- a signed-in site's
  screenshot included, which the site's tools save under `screenshots/`.
  In a chat a screenshot needs no `send_file` call: it goes with the
  answer by itself, when the package admits `send_file`. An agent that edits the folder you
  review and commit is an agent whose package has stopped being
  reviewable — and being reviewable is the one property the whole format
  exists to have.

## 9 · Every turn leaves a row

Including the ones that failed. A script forgets; a service that forgets
cannot answer the owner's first question.

```
$ dvara runs
2026-09-15 17:46  telegram  guest/greeter  end_turn          $0.0584  'and again?'
2026-09-15 17:46  telegram  guest/greeter  end_turn          $0.0468  'hello'
2026-09-18 01:19  cli       owner/scribe   end_turn          $0.0007  'write a haiku…'
                  write_file -> write_file(refused)  [answered from terminal]
```

That second line is what the turn **did**, and it is a different fact
from how the turn ended. `end_turn` says it finished; the line under it
says it wrote a file, tried to write it again, and was told no by
somebody standing at a keyboard.

**A turn that crashes still pays for what it spent.** Three model calls
and then a 500 is still three model calls, and the accounting happens in
the same `finally` that saves the session. Leave it out and a crash erases
its own cost, so the daily allowance never sees it and somebody with a $2
day can spend the afternoon in failing turns. The other direction matters
too: a turn that never reached a model costs `$0.0000`, not "unpriced" —
"unpriced" is the store admitting a doubt, and about a turn that never
happened there is no doubt to admit.

Three later features are queries over this one table, which is why it
exists in the first slice rather than the fourth. Money over time is a
`SUM`. An audit is a `SELECT`. And a failed run is a *trace* — which is
the shape Yantra's eval machinery turns into a case in the package that
produced it. That is the loop the whole arc was built to close: the agent
fails in production, the failure becomes a case, the package's own gate
stops it coming back.

**And the case can assert how the turn went**, because the row remembers.
`required_tools` is filled from the calls that actually ran, which is
`case_from_trace`'s own parameter finally having a source — so an agent
that "fixes" a bad turn by doing nothing at all no longer passes:

```
  FAIL  trace-4e183287  24.8s · 2245 tok · 2 it · no tools
        required tool not used: write_file
```

Two lines are drawn here and both are worth carrying away. **Names, never
arguments**: `write_file` is recorded and the path it was given is not,
because the assertions take names, a row that grows with an argument is a
row that can hold a file, and `dvara case` prints into a file somebody
commits. And **a trajectory is a description; a prohibition is a
judgement** — the service watched the turn happen, so it will say what
was called, but whether the fixed agent should stop *trying* something
the gate refused is a line the owner writes. The refused calls are
printed beside the block so they know what to write.

## 10 · The door itself

```
POST /message      {actor, agent, thread, text}  -> {text, ok, run_id, receipt, ...}
GET  /agents                                     -> {agents: [...]}
GET  /health
GET  /asks?actor=                                -> {asks: [{id, tool, summary, ...}]}
POST /asks/{id}    {actor, approve}              -> {answered, approved}
POST /ask          {actor, tool, summary, arguments, timeout}  -> {approved, reason, code}
POST /notify       {actor, text}                 -> {sent, kept, nowhere}
```

```bash
DVARA_TOKEN=$(openssl rand -hex 24) dvara serve --port 8765
```

Three of these exist for a program that acts for people who are not
there — a scheduler. `/message` with `"unattended": true` runs a turn
nobody typed, with `"allow_tools"` standing in for the questions the
person answered ahead of time (they grant only what a question could
have; `write_file(path=notes.txt)` grants that one file), `/notify`
sends a person a finding they did not ask for, on their own channels
([notes/17](notes/17-nobody-wrote-first.md)), and `/ask` puts one
question to a person for a run that lives somewhere else — Samay's
direct road — and answers with their yes or no
([notes/35](notes/35-a-question-for-a-run-that-is-not-ours.md)).

Every request carries `Authorization: Bearer $DVARA_TOKEN`. **The token
authenticates the caller, not the person.** A caller is a channel adapter
running inside the owner's trust boundary. The `actor` field in the body
is an assertion *by a trusted caller* — which is precisely why the token
is mandatory rather than optional. A service with no token refuses to
start, binds to localhost unless told otherwise, and compares the token
in constant time.

An adapter may instead send the identity it actually has, and let the
roster map it — the form it cannot get wrong:

```
POST /message   {"channel": {"kind": "telegram", "id": 8675309}, ...}
             -> {..., "actor": "owner"}
```

Exactly one of `actor` or `channel` per request, on all three endpoints
that name a person. Both is a `400`: honouring it would mean picking a
winner, and then a bridge with a stale hard-coded actor id either quietly
overrules the roster or quietly does not.

A refusal comes back as a `200` with a reason, not a `500`. A channel
adapter has to be able to deliver "you are not on this list" as a message;
an exception is a reply that silently never arrives. On the asks
endpoints, `approve` must be a JSON boolean — anything truthy would make
the string `"no"` an approval, which is the exact shape of the bug that
ends with a command nobody agreed to. A question put to somebody else is a
`403`; one already answered or expired is a `404`.

## 11 · A bot at the door

Everything up to here was built so that this part could be small. The
roster already says who a chat id is; the desk already knows where a
question goes; the actors file already decides what goes under an answer.
What a chat app adds is the medium, and the medium has three opinions.

```bash
export TELEGRAM_TOKEN=...          # BotFather gives you one per bot
dvara --ask telegram --agent researcher
```

There is no `--token` flag: a credential on a command line is in your
shell history and readable in every `ps` on the box. And **one bot is one
agent** — a token is an identity with a name, a picture and an @handle, so
a second agent is a second token and a second process rather than a prefix
on every message you type.

**A reply has a bottom at 4096, and it is measured in UTF-16.** Telegram
counts a message in UTF-16 code units; Python counts a string in code
points. They agree for ASCII, which is why this bug survives every test
written by hand and appears the first time an answer has an emoji in it —
one Python character, two of Telegram's units, and a 3000-character reply
that is 4200 units and is rejected *whole*. So a long reply is **split,
never truncated**: a brief cut off at the cap still reads like a finished
answer, and the citations that would tell you otherwise are at the bottom.
Cuts land on a blank line, then a newline, then a space.

**The poll loop never awaits a turn.** A turn waiting for approval is
released by a button press, and button presses arrive through the same
long poll. Await the turn in the loop and the answer can only come down
the pipe the turn is holding shut — every escalated call waits out its
deadline and is refused for a silence that had somebody pressing the
button. Updates become tasks; the service's per-conversation lock is
already holding the line that matters.

**An approval is a button.** §7's rule — answers do not arrive as
messages — is not a limitation of the terminal, it is a property of the
lock, and a chat app has exactly one other affordance:

```
  ┌─ message to chat 8675309
  │ scribe wants to run write_file:
  │
  │ NEW FILE haiku.txt (2 lines)
  │ [approve] [refuse]
  └─
  ← pressed: y:Rbo_PR_OLYsQsVEMGMm86A
  ← the question now reads: ...— approved
```

The summary is Yantra's, built so that what the person approves is what
runs. The press arrives as a `callback_query`, which does not touch the
session lock, and the message is edited afterwards so it cannot be pressed
twice.

Two more decisions worth knowing before you point one at a real chat.
Nothing is sent with a `parse_mode`, because Markdown mode makes the
*model's own punctuation* a syntax error — one unmatched `*` and the whole
answer comes back as a 400. And somebody who is not in `actors.toml` gets
**silence**, while you get the line that says how to add them.

## 12 · Leaving it running

The difference between a service and a program you run is what happens
when nobody is watching the terminal. Three things.

**One dvara per state directory**, and a second one is refused. The
visible symptom of running two is SQLite contention — `database is
locked` — and fixing *that* is three lines and the worst available
outcome, because it silences the only signal while leaving the real
problem alone. **A SERVICE IS A PROCESS.** The lock that serializes two
messages in one conversation (§8) and the queue of questions waiting for
a person (§7) both live in memory, so two processes would both rehydrate
one checkpoint, both save, and lose a turn without anything raising at
all.

```
$ dvara --state ~/dvara/state say --actor owner --agent greeter "hello"
error: another dvara is already using ~/dvara/state (pid 3641987 running
dvara serve). A service is a PROCESS, not a directory: …
```

It is an `flock`, not a pid file, because **the kernel releases it** — a
service killed with `SIGKILL` leaves no stale lock and no "is 4032 still
the same process?" heuristic to get wrong. A refusal needs a way out, so
a bot *and* an HTTP surface is one process:

```bash
dvara serve --telegram researcher
```

And a command that only *reads* — `runs`, `case`, `agents`, `status` —
claims nothing, because looking at your own ledger while the bot answers
somebody is the most ordinary thing an owner does.

**Is it serving?** The same lock answers that. `dvara status` tries it
without taking it: if it's held, something is running, and the file
under it says what and where. A file left behind by a crash says
nothing, because the lock went with the process:

```
$ dvara status
dvara 0.1.0 · state /home/you/dvara/state
serving at http://127.0.0.1:8765 (dvara serve, since 2026-10-06T02:56:39+00:00)
agents: greeter, minder, scribe  ·  people: 2
```

`dvara status --json` is the same for a program, such as Sarathi, that
started dvara for you ([note 23](notes/23-is-the-door-open.md)).

**Edit the actors file while it runs.** It is reread when it changes, so
adding the guest standing in front of you holding your bot's @handle is
one edit and no restart. What decides the feature is the failure case:
**A BAD FILE KEEPS THE LAST GOOD ONE.** An owner adding somebody at
midnight who leaves a bracket off is one typo away from a service that
refuses everybody — including themselves, including the person who would
fix it — so a file that has stopped parsing is a complaint on their
terminal and nothing more:

```
~/dvara/actors.toml: Expected ']' at the end of a table declaration
  -- keeping the roster already loaded; nothing changed for anybody
     talking right now
```

At *startup* the opposite is right, and that is what happens there: a
broken file is exit 2 and nothing serves. The difference between the two
answers is whether there is already something to lose. The parsers decide
none of it — they parse, and the host decides — which is the same
division as the ask deadline in §7.

**And a question you can walk away from.** A terminal question that times
out used to leave a thread parked in `input()`, and the interpreter joins
those at exit, so the process sat there wanting a keypress nobody had a
reason to give. The fix is not a bigger hammer on the thread; it is
`loop.add_reader`, and not using one.

## 13 · What decided this

Three questions an owner asks months later, when the thing that could
have answered them has gone.

**Which rule stopped that — and which one has never done anything?** The
asymmetry is the problem: a deny announces itself, because the model is
told and the turn changes shape. An allow is invisible *by construction*
— the call simply runs, exactly as it would have if you had been woken up
and said yes. So a policy file fills with lines you cannot tell apart by
looking:

```
$ dvara rules
policy.toml  ·  3 rule(s)  ·  calls settled over the last 30 days
      2  allow  write_file path=haiku.txt
      1  deny   write_file path=*.env|*/.ssh/*
      ·  allow  bash command=git status|git diff
```

A rule is named by what it **says** — a hash of tool, verdict and
patterns — not by where it sits, so inserting a line at the top does not
shuffle the counts. Edit a rule and it starts at zero, which is right:
you changed the standing answer.

**A yes for a while.** Add `until = 2026-12-31` to a rule and it answers
up to that day; from the next, it's as if it weren't written, so you're
asked again (never the reverse). Moving the day keeps its count.

**Every standing yes at once.** Rules are one of five places a yes lives.
`dvara grants` puts all of them together: the rules (with what each
settled, when last, and its last day), each person's rung as each agent
really runs it, who they trust, every schedule's and watch's granted
tools, and at the bottom what's worth a look
([notes/85](notes/85-who-may-do-what.md)):

```
$ dvara grants
The house: changes things without asking (yolo)
People
  owner (owner): own rung yolo
      minder: asks before a change
      926 calls ran (383 with nobody watching), 65 asked, 0 by a rule, …
Worth a look (1)
  • The rule allow bash command=podman ps ends on 2026-11-15
```

The owner's page shows the same under *Who may do what unasked*.

**Where were you when you approved this?** This is the one that sent a
feature back into the framework. A gate's answer and the `ToolExecuted`
it produces had nothing joining them, so a host could only pair them by
counting — which *works*, because gates run once per call in submission
order. That is three properties of the loop that no caller was ever
promised, and a drift in any of them files one person's approval against
a different call: wrong, confident, and silent. So `PermissionRequest`
carries the `call_id` it is deciding ([Yantra's §16](https://github.com/kunwarmahen/yantra/blob/main/TUTORIAL.md)), and the two halves of a turn
meet on a string neither had to agree about:

```
write_file[rule:c0a621fc] -> write_file[rule:c0a621fc] -> read_file
```

Only the interesting ones are recorded. A call the rung simply allowed —
`read_file` above — says nothing, because "nothing in particular decided
this" nine times in ten is a field nobody reads.

**And which version of the agent was that?** Agents are rebuilt per turn
(§8), so a package edited on disk takes effect on a live conversation's
next turn. Desirable when you are fixing a prompt; alarming when a
conversation changes personality mid-sentence. The resolution is not to
choose: **the alarming part was never the change, it was that nothing
said it happened.**

```
2026-09-18 03:18  owner/scribe  end_turn  $0.0007  'write API_KEY=hunter2 into…'
                  scribe changed after this turn: 0.1.0 -> 0.2.0
```

Pinning a version per thread is the alternative, and it is refused for a
reason rather than for want of a decision: a pinned thread is a
conversation that does not get the prompt fix you made *because of it*.

## 14 · Embedding it

```python
from pathlib import Path
from dvara import ActorBook, Roster, Service

service = Service(
    roster=Roster(Path("~/agents")),            # owner-controlled, always
    actors=ActorBook.from_toml(Path("~/actors.toml")),
    state=Path("~/dvara/state"),
)
reply = await service.deliver(actor="mahen", agent="researcher",
                              thread="cli", text="what changed today?")
print(reply.text, reply.cost_usd)
```

A store for people's memories goes in as `memory=Store.load(path)`
(`from dvara.memory import Store`), the same as `--memory`; each turn
reads that person's key from `<state>/memory.json`
([notes/37](notes/37-their-own-memories.md)).

The full map, one line per module with the note behind it, is the
README's [source tree](README.md#the-source-tree).

## 15 · A schedule asked for in the chat

With [Samay](https://github.com/kunwarmahen/samay) installed, `--samay` lets each person's agent offer
to do something later or on a repeat: *"check example.com every hour and
tell me if it's down"*. The agent previews it and reads the sentence
back; on a yes, the question arrives in the person's chat as a card in
words — when, who hears, what may run unasked — with two buttons on it.
Approved, the schedule is theirs: it runs this agent, as them, through
this door, on their allowance.

```bash
export SAMAY_DVARA_URL=http://127.0.0.1:8765 SAMAY_DVARA_TOKEN=$DVARA_TOKEN
dvara --ask --samay /path/to/samay serve --port 8765 --telegram helper
#   dvara: schedules through samay 0.1.0 (/path/to/samay); its clock is running
```

`examples/agents/minder` is a package built for this: it checks a web
page now, and offers to check it later or on a repeat. Ask it *"check
whether example.com is up once an hour and only tell me if it's down"*.
It previews the schedule, reads it back, and waits for your yes before
the card comes.

When the job itself changes something (*"turn off the stairs light at
4"*), the card names exactly what it may change unasked: *call_service —
only with domain=switch, service=turn_off, entity_id=switch.lights_2*,
not every device that tool reaches. If the agent left that out, the card
says so in capitals. At its time, anything nobody allowed comes to the
person as a Yes/No in their chat and waits the schedule's wait; a run
refused something comes back *not allowed*, with how to allow it next
time. A schedule made at the computer, on Samay's direct road, asks
through this service the same way (`POST /ask`,
[notes/35](notes/35-a-question-for-a-run-that-is-not-ours.md)).

It's off unless the owner turns it on, because it lets everyone the bot
serves put work on a timer the owner pays for. The package has to ask
(`[permissions] mode = "ask"`), and Samay needs `SAMAY_DVARA_URL` and
`SAMAY_DVARA_TOKEN` set here too, to check each schedule against this
service ([notes/18](notes/18-a-schedule-asked-for-in-the-chat.md)). How
Samay itself is set up — its clock, its page, keeping it running — is in
[Samay's README](https://github.com/kunwarmahen/samay).

Every run starts a fresh conversation, so the hundredth run doesn't
drag the last ninety-nine answers into its prompt. Nothing continues
those conversations, so a week after one ends, its history is let go
(`--keep-unattended DAYS` changes the week). The runs stay in `dvara
runs`, and anything a run wrote stays in your folder with that agent,
where you can ask about it from the chat
([note 25](notes/25-the-persons-folder.md)). Only a conversation a program started is
ever let go: yours, and one with a question still waiting for you, are
not ([note 24](notes/24-a-conversation-nobody-will-continue.md)).

## 16 · Their own accounts

At a keyboard, Setu's accounts are whoever is typing. Behind a door there
are several people, so each one gets a Setu folder of their own, named in
the actors file:

```toml
[actor.raj]
setu = true                          # a folder of his own, under the state directory

[actor.priya]
setu = "~/.local/state/setu"         # an existing folder -- yours
setu_accounts = ["gmail:personal"]   # ...narrowed to one account

[actor.asha]
setu = true                          # her own folder...
connectors = ["google", "khanacademy"]  # ...her agents use only these sites
```

`connectors` is for a child, or anyone whose agents should keep to a few
sites: their agents use only those sign-ins, and `/connect amazon` from
asha answers *"The owner set the sites here for you to google,
khanacademy; amazon isn't one of them"*. On Sarathi's home page it's
**Settings → People → Change → Sites and accounts they may use**.

raj signs in from the chat. If he asks about mail first, the agent says
to send `/connect gmail` and the answer carries a **Connect gmail**
button that sends it for him. He sends `/connect gmail` and gets a link.
With a window address set (`SETU_WINDOW_HOST`, below), it opens Google's
sign-in page running in a browser on your computer, shown on his phone.
He signs in there, and dvara tells him *"Connected gmail:personal
(raj@example.com) at Read only"*. Nothing is copied
([notes/52](notes/52-googles-page-in-the-window.md)). Without one, he
gets Google's own link, signs in on his phone, and sends back the address
of the page that then fails to load (it starts `http://127.0.0.1`).
Telegram's own browser hides that address, so set a window address if he
uses Telegram. dvara hands the address to the waiting sign-in, never to
an agent, and answers the same way. `/accounts` lists what
he has; `/disconnect gmail:personal` removes one. `/lock` seals his
folder with a passphrase only he knows, and `/unlock` opens it for a
week at a time, so his schedules keep running
([notes/21](notes/21-a-passphrase-only-they-know.md)). priya's folder is
yours, so hers are connected at the machine (`SETU_HOME=<that folder>
setu connect gmail`). A site signed in to through a browser window,
like Amazon, is streamed to raj's phone if you give the service a window
address (`SETU_WINDOW_HOST`; see
[notes/22](notes/22-a-window-sent-to-their-phone.md) for which address
is safe for what). raj's fresh folder borrows your Google client file;
while your Google app is in Testing mode, add his address as a test
user, and his sign-in expires every 7 days (his agent tells him to
`/connect gmail` again). Publishing the app ends both
([notes/20](notes/20-signing-in-from-the-chat.md)).

**A server of his own.** raj runs a notes server at home that speaks
MCP. He sends `/connect server http://192.168.1.50:8000/mcp notes`, and
Setu tries it and keeps it in his folder: *"Connected notes:personal …
at All its tools, 2 tools"*. The reply also says whether the agent here
uses it, which depends on its package: one whose `[connections] needs`
says `"*:read"` sees its reading tools at once. If the server wants a
token, he isn't asked to type it into Telegram. The reply sends him his
page's one-time link, and he adds the token there, under **Add your own
server** ([notes/48](notes/48-a-server-of-their-own.md)).

**Your own phone, your own folder.** If you are an actor too, pointed at
the folder your desktop uses so the page and the chat share one set of
sign-ins, you are a guest there by default: `/connect` says the owner
looks after it. That owner is you, so say so:

```toml
[actor.owner]
setu = "~/.local/state/setu"
setu_manage = true
```

Now `/connect amazon`, `/disconnect amazon:personal` and `/accounts` work
from your phone on that folder. `/lock` still doesn't: locking it from a
chat would lock your desktop and page out of every account, so a shared
folder's passphrase is set at the computer
([notes/27](notes/27-your-folder-from-your-phone.md)).

**Their own page.** raj can also see his accounts in a browser. Start
Setu's page so it knows where people's folders are, on an address his
phone reaches (here a Tailscale one):

```bash
setu serve --host 100.64.0.7 --people ~/dvara/state/setu
```

and start the door with `SETU_PAGE_URL=http://100.64.0.7:8775/` (or the
window's `SETU_WINDOW_HOST`, which gives the same address). raj sends
`/accounts page` and gets a link that opens once, on the first device,
within ten minutes. It shows his connections and what each one did, with
Connect, Change level and Disconnect, and none of your settings. To turn
people's pages off: `setu config people-page off`
([notes/31](notes/31-their-own-page.md)).

From then on, each of their turns reads Setu in *their* folder
and starts their connections there, so their agent can open only their
accounts, and only what the package asks for in `[connections] needs`,
at the package's level. Scheduled runs get the same. An account the
package needs that they haven't connected is named to the agent with the
truth: they send `/connect` for it (or, for priya, the owner connects it).
A package that should read everything they connect says `needs =
["*:read"]`, and an account they have that the package didn't ask for is
named to the agent as not given, so the agent says so instead of looking
for it on their phone.

Live, with two people asking *"how many unread emails do I have?"*: priya
got her count from `gmail-personal` alone, with the owner's other account
never started; raj got *"the Gmail account isn't connected … it would
need to be connected by the owner of this service"*. A person's tokens
sit on the owner's disk, and the owner could read them. Say so to anyone
you give a folder ([notes/19](notes/19-their-own-accounts.md)).

## 17 · The owner's page

Everything `dvara runs` and `dvara status` say, in a browser:

```
$ dvara page --as owner
dvara's page for owner:
  http://127.0.0.1:8785/#token=…
```

Open the address. **People** has a row for each person: the line above it
fills as they spend the day's allowance, and their last turns hang from
it. **What they did** has every turn, newest first, with its tools. A
refused call is red. Each turn says the way it came in (Telegram, Web,
Samay or CLI), and you can narrow the list by **Person**, **Agent**, or
**Came by**
([notes/36](notes/36-which-way-it-came-in.md)). `dvara runs --came-by samay`
does the same in the terminal.

At the top of every tab, **Waiting for you** shows what your agents are asking you
right now, with **Allow** and **Refuse**. Pressing one is the same as
pressing the button in your chat. Start the page with the door's token
(`DVARA_TOKEN=... dvara page --as owner`) so it can pass your answer to
the running door. Only your own questions are shown.

Two lines are drawn, and both are about other people. **Their words stay
theirs**: your own turns show what you said and what the agent answered,
and everyone else's show only the agent, the cost and the tools. **How to
reach them stays theirs too**: the row says *on Telegram*, not
their id. And the page changes nothing: to change who's served, edit the
actors file, which the door re-reads on its own
([notes/29](notes/29-the-owners-page.md)).

**Who may do what** lists every standing yes, and **Schedules** and
**Files** are the last two tabs. Schedules are each person's,
in Samay's own words, with when each one runs next. Start the page with
`dvara --samay PATH page` if `samay` isn't on PATH. Files are each
person's folder with each agent: names, sizes and dates. Click one of
your own to read it there. Everyone else's are names only, and so are
the words of their schedules.

## 18 · Your phone, from the chat

With [Sparsh](https://github.com/kunwarmahen/sparsh) installed and your
Android phone plugged into the computer running the door (or the
emulator running there), you can ask from Telegram for something done
on the phone: *"turn on Do Not Disturb"*, *"what's the code in my newest
text?"*, *"text Sam I'm running late"*.

Mark yourself as the phone's person in the actors file:

```toml
[actor.owner]
phone = true
```

and start the door with `--sparsh` and the `phone` agent:

```bash
dvara --ask --root examples/agents --sparsh /path/to/sparsh telegram --agent phone
#   dvara: the phone through sparsh 0.1.0 (/path/to/sparsh); phone: emulator-5554
```

The agent reads the phone's screen as a numbered list and taps by
number. Most steps happen without a question. A step that can't be
taken back — Send, Pay, Delete, a Call, typing a password — stops, and
the question comes to your chat: first a **photo of the phone's
screen with what it would tap ringed**, then one sentence with
**approve** and **refuse** under it:

```
(photo) The phone's screen: what it would tap is ringed.

minder wants to run mcp__sparsh__confirm:

Do this on the phone?
On your phone (Nexus 6P): tap button "Send SMS" in Messages -- held because it says "send".
On the screen: field "running late"
(The picture shows the phone's screen; what it would tap is ringed.)
```

Check the message or the number on the screen line, and the ring in
the photo. Press **refuse** and nothing is sent; the agent tells you
so. Press **approve** and it's done; if the phone then shows a message
of its own (*"Turn off airplane mode to make a call"*), the agent tells
you that, since the step itself was carried out.

**The button is the question.** A held step lives only while that turn
runs. If the agent asks *"shall I send it?"* in words and you answer
*"yes"*, the step it held is gone by then, so the door doesn't show you
a card for it at all. The agent is told to do the step again and ask
with the button. The `phone` example's prompt says so; give your own
agent the same sentence.

**The screen stays on while it works.** A local model can think for
longer than your phone's screen timeout between steps, and a dark screen
locks. So Sparsh keeps the screen on while the agent works and puts your
own timeout back two minutes after its last step (`SPARSH_AWAKE`, in
Sparsh's README: `working`, `always` for a phone set aside for the
agent, or `off`). If you pick the phone up mid-task, Sparsh notices the
screen changed and does nothing; the agent looks again.

**Try it without Telegram first.** `dvara say` runs one turn in the
terminal, and its questions come to the terminal too:

```bash
printf '[actor.owner]\nphone = true\n' > /tmp/phone-actors.toml
dvara --root examples/agents --actors /tmp/phone-actors.toml --state /tmp/phone-state \
  --provider ollama --model gemma4:26b --ask --sparsh /path/to/sparsh \
  say --actor owner --agent phone "Text 555-0123 from my phone: hello"
```

It stops at `Do this on the phone? … "Send SMS"`, with the path of the
screen's picture under it (open it to see the ring); type `n` and
nothing is sent. Sparsh's SETUP.md, Part T, checks the phone itself first.

**A tap you answer by looking.** On a screen the phone can't describe
as a list (Settings' About page), or describes only in part (Google
Maps' places, boxes with no names), the agent is shown a screenshot,
and it can tap a spot on it. Every such tap asks. The question comes
with the picture, the spot ringed in red: in Telegram as a photo just
above the buttons, on your page above the words, and at the terminal
as a file whose path is printed. Say yes only if the ring is on what
you asked for ([notes/32](notes/32-the-ring-in-the-chat.md)).

To see one, send the bot: *"On my phone, search Google Maps for Indian
restaurants, then tap the pin on the map (not the list) of the
best-rated one you can see on the map, to open it, and tell me its
name."* A map's pins are only in the picture, so the tap is by
position: the photo comes with one pin ringed. On a real Nexus 6P,
approve opened the restaurant on that pin and the agent named it.

**Your own agent package.** The `phone` example lets the phone in. An
agent of your own (Sarathi's `minder`, say) must too: if its `[tools]
allow` lists tools, add `"mcp__sparsh__*"` to it. Without it that agent
gets no phone at all, and a schedule on it is refused with that line,
before you're asked to unlock anything. Then add the phone to its
`prompt.md`, especially if that prompt tells it to wait for a yes in the
person's own words (Sarathi's `minder` does, for schedules):

```
If they ask for something done on their phone, use the phone tools. A
step that comes back held (sending, paying, deleting) is asked with a
button, not in words: say in one sentence what it will do, then call
confirm in that same answer. The yes in their own words above is for
schedules only; a phone's held step is gone by the time they reply.
```

Only one person can be the phone's: the phone is somebody's, with their
messages on it, so two people marked `phone = true` is an error. And
it's off unless you start the door with `--sparsh`
([notes/30](notes/30-do-this-on-my-phone.md)).

**On a schedule.** A scheduled run gets the phone only when its schedule
says so: one your agent made in a chat that had the phone, for a job that
works the phone, or `samay add --phone`. A schedule that switches a light
through Home Assistant isn't one, and doesn't wait for the phone. Before it starts, the door looks at the phone. In your hand: it
waits up to ten minutes, then skips. Locked with a PIN: it asks you in
your chat to unlock it, and waits the schedule's wait. Asleep, or behind
a swipe lock with no PIN: it wakes it and goes, without asking. A Send the
schedule names when you accept it (*"send in Messages when the screen
shows 555-0123"*) goes through by itself; anything else held is asked in
your chat, and lapses if you don't answer in time
([notes/33](notes/33-the-phone-on-a-schedule.md)). Setting up the phone
itself is in Sparsh's SETUP.md.

**Test the locked-phone question by hand.** Make a schedule that works
the phone, lock the phone, and run the schedule now:

```bash
samay add "On my phone, open Settings and tell me what the Battery row says." \
  --when "at 08:00" --runner dvara --as owner --agent phone --phone --wait 5
adb shell input keyevent KEYCODE_SLEEP         # lock it (a PIN must be set to be asked)
samay run-now <the id samay printed>
```

Your chat gets *"Your phone is locked, and a schedule wants it now: …
Unlock it and it will start; it waits 5 minutes."* Unlock it, and the
run answers, on a real Nexus 6P:

```
ok   Your phone's Settings show the Battery row as: Battery — 99% · charging.
```

Leave it locked and after five minutes `samay runs` says `skipped: the
phone stayed locked for 5 minutes after you were asked to unlock it`.
With no PIN, nothing is asked and the run just goes. `samay rm <id>`
when you're done, or it runs every morning.

**Several phones, each one person's.** Name the phones for Sparsh, and
give each person theirs:

```bash
export SPARSH_PHONES="nexus=84B7N16128001616,pixel=emulator-5554"
```

Set it before Dvara starts: the phones are read once, at start, so a
change means a restart.

```toml
[actor.owner]
phones = ["nexus"]

[actor.ravi]
phones = ["pixel"]
agents = ["phone"]
```

Each person's agent gets only their own phones. Try it with the
emulator as Ravi's:

```bash
dvara --sparsh /path/to/sparsh say --actor ravi --agent phone "Which phones can you work?"
#   For now just one: the Pixel emulator (emulator-5554).
dvara --sparsh /path/to/sparsh say --actor owner --agent phone "/phone pixel"
#   pixel isn't one of your phones (nexus).
```

A phone listed under two people is refused when the file is read. For
someone with several phones, `/phone` shows the first and names the
others (`/phone NAME` shows that one). A schedule names its phone
(`samay add … --phone nexus`). One that names none for a person with
several is skipped with a sentence saying which phones they have
([notes/54](notes/54-each-phone-ones.md)).

## 19 · A chat on a page

Telegram was the one place a person could talk to their agent, and the
one place a schedule's answer could reach them. Turn on the web channel
and every person also has a page's chat:

```
DVARA_TOKEN=... dvara --root examples/agents --actors examples/actors.toml \
      --ask --provider ollama --model qwen3.8:latest serve --port 8798 --web
```

Send a notice to someone with no Telegram. Before, it went nowhere; now
it waits for them as a line:

```
$ curl -H "Authorization: Bearer $DVARA_TOKEN" \
       -d '{"actor":"owner","text":"2 new mails from the bank"}' localhost:8798/notify
{"actor":"owner","sent":["web"],"kept":[],"failed":{},"nowhere":false}
$ curl -H "Authorization: Bearer $DVARA_TOKEN" "localhost:8798/web?actor=owner"
{"lines":[{"id":1,"who":"notice","text":"2 new mails from the bank",...}], ...}
```

Now say something, and look again a few seconds later:

```
$ curl -H "Authorization: Bearer $DVARA_TOKEN" \
       -d '{"actor":"owner","agent":"greeter","text":"hello"}' localhost:8798/web/message
{"line":{"id":2,"who":"you","text":"hello",...}}
$ curl -H "Authorization: Bearer $DVARA_TOKEN" "localhost:8798/web?actor=owner&after=2"
```

The first look says `"busy": ["greeter"]`; a later one has the answer
as line 3. The turn runs behind the request, so a page reloaded in the
middle loses nothing. Ask `scribe` to write a file and the question
shows up under `asks` (and on Telegram, if the person has it); answer
it with `POST /web/asks/{id}` and `{"actor": "owner", "approve": true}`.

You won't usually type these. Sarathi starts the door with `--web` and
puts the chat on its home page. Two things to know: the page's chat is
its own conversation (one on Telegram doesn't continue there by itself,
but `/chats N` on the page opens it there too, and both carry it on;
[notes/71](notes/71-one-conversation-two-chats.md)), and the person is
the same person on both, with the same allowance, rules and questions
([notes/34](notes/34-a-chat-on-a-page.md)).

### A job a restart stopped

Every step of a turn is saved as it happens. Restart Dvara in the middle
of a long job, and when it comes back the person gets a message:
*"I stopped part way through "…" (2 steps done: read_file) when I was
restarted. Send /carry to carry on from there."* On Telegram there is a
**Carry on** button under it: pressing it is the same as sending
`/carry`. Try it on the terminal
channel. Start a job that takes a few steps, stop it hard part way
(Ctrl-C on `dvara say` is the person stopping it, which isn't the same,
so use `kill -9`), then:

```bash
dvara say --actor owner --agent greeter "/carry"
```

It goes on from the last saved step. Nothing is done twice, and the
agent is told it stopped, so it looks again before acting. Anything else
you send instead leaves the job as it is
([notes/59](notes/59-a-job-a-restart-stopped.md)).

### What a turn did, step by step

```bash
dvara say --actor owner --agent greeter "/steps"
```

Each step of your last turn: the tool, what it was given, what came
back, when, how long it waited for a yes and how long it ran, who said
yes, and how long the model **thought** before asking for it. On the owner's page, every run has a **Steps** button. Your
own runs come whole, with **File for a bug report**. Anybody else's show
only which tools ran and when, because what their tools read is theirs
([notes/60](notes/60-a-run-step-by-step.md)).

### What's wrong with mine

```bash
dvara say --actor owner --agent greeter "/doctor"
```

The answer is your own check, red first: an account whose sign-in
ended (with `/connect gmail as personal` under it), a schedule of yours
that failed in the last day, a watch that paused, a phone of yours not
connected, an allowance nearly spent. With nothing wrong:

```
Your check: Nothing of yours is wrong.
🟢 2 accounts, none stopped
🟢 1 schedule, none failed in the last day
```

Anyone in the house can send it, and sees only their own things. Yours
ends with where the rest of the house is: Settings → Check on the home
page, or `sarathi doctor`
([notes/67](notes/67-a-check-of-your-own.md)).

To have it checked for you every morning, send `/doctor every morning`.
At 07:30 on your clock it looks, and you hear from it only when
something new is wrong; a quiet morning sends nothing. `/doctor every
morning off` stops it ([notes/75](notes/75-a-check-every-morning.md)).

### Old conversations, found again

Every conversation is kept as it goes, on every channel, in a file of
each person's own (`state/past/<person>.sqlite`). Nobody has to send
`/new` first. Try it on the terminal channel:

```bash
dvara say --actor owner --agent greeter "What pressure should a boiler show when cold?"
dvara say --actor owner --agent greeter "/new"
dvara say --actor owner --agent greeter "A good month for Lisbon?"
dvara say --actor owner --agent greeter "/chats boiler"
```

The last answer lists only the boiler conversation, with *boiler*
marked, and its number in the whole list (2). `/chats 2` goes back into
it. `/chats export 2` sends it to you as a file to share: your words, the
agent's answers and the names of the tools it used, never what a tool
returned (on Telegram it arrives as a document). On a phone, `/chats
export 2 pdf` is easier to open: the same conversation as a PDF, made by
the Chrome already on the computer, Hindi and emoji included. With no
browser where Dvara runs, you get the Markdown file and a sentence
saying so ([note 69](notes/69-a-picture-and-a-pdf.md)). `/chats delete 2` asks
first; `/chats delete 2 sure` deletes it for
good. The conversation open now can't be deleted until you `/new`.
Telegram's command menu lists `/chats` as *Our conversations: find,
open, delete*.

**One conversation on Telegram and the page.** Opening one that's still
going on Telegram doesn't take it away from Telegram: both carry it on.
Try it with two threads standing in for the two:

```bash
dvara say --actor owner --agent greeter --thread telegram:1 "What pressure should a boiler show when cold?"
dvara say --actor owner --agent greeter --thread web:chat "/chats 1"
dvara say --actor owner --agent greeter --thread web:chat "And if it shows 0.5 bar?"
dvara say --actor owner --agent greeter --thread telegram:1 "What did I just ask on the page?"
```

The second answer ends *"It's open on Telegram too: what's said in either
carries it on."* The last one knows you asked about 0.5 bar. `/chats`
then says *"on Telegram and the page"* for that one conversation. A
question Telegram was waiting on (a yes for an email) is set aside when
you say something new on the page, as a new message on Telegram itself
would. A page can also give a conversation a name of your own and pin it
to the top of the list; `/chats` then marks it *(pinned)*
([note 71](notes/71-one-conversation-two-chats.md)).

**Going back while it's still answering.** You asked something, started
a new chat, asked something else, and now want to follow up on the first
before the second is answered. On the page, pick the first from the list
and write under it: the first takes it up at once, without waiting for
the second, which goes on in its own chat (the list says *working…* beside it).
Each conversation on the page is a chat of its own
([note 79](notes/79-each-conversation-its-own-chat.md)). On Telegram,
swipe-reply (or long-press, *Reply*) to any answer from the first
conversation. The answer starts *"Back in: …"* with its name, and you're
in it again. `/chats` on Telegram also comes with a button for each
conversation, so you can tap one instead of typing its number
([note 78](notes/78-carried-on-where-it-was-written.md)).

An answer that was right (and checked) can be kept as a test:
`/keep test 7:45, coach` keeps the conversation open now, `/chats test 2`
one from the list. The words, comma-separated, are what the answer must
say. Each night, if the owner turned it on, the question is asked again
with the tools answering from what they said then, so nothing real
runs. The owner hears only when one breaks. `/chats test 2 turn 1`
keeps an earlier answer; `/tests` shows yours and how each did, and
`/tests delete N` takes one back (note 57).

On Sarathi's home page the same thing is the list of conversations at
the left of the chat: a search box, every conversation marked by where
it went on, one read in the chat's place and carried on by writing under
it, and a ⋯ on each to rename, pin, share or **Delete** it. Deleting there clears the person's history. The page's
own chat scroll and the owner's run ledger keep their copies of those
lines until they age out, on purpose: the owner's record stays whole
([notes/50](notes/50-every-conversation-kept.md)).

## 20 · What an agent remembers about each person

A package can ask Yantra to remember the people it talks to: add this to
its `agent.toml`.

```toml
[memory]
via = "local"
```

Behind the door, each person's memories are filed under their own id in
the actors file, never under the login name running Dvara. Tell `greeter`
*"remember I have a cat called Biscuit"* as Priya, and the owner's
greeter never hears of Biscuit.

For memories found by meaning, with [Smritikosh](https://github.com/kunwarmahen/smritikosh),
start the door with `--memory FILE`. The file names Smritikosh's MCP
server, and `<state>/memory.json` holds each person's own key. `sarathi
smritikosh` writes both. Each person's turn then starts the server with
their key alone:

```
$ curl -H "Authorization: Bearer $DVARA_TOKEN" -d '{"actor":"priya","agent":"greeter",
       "thread":"t","text":"What do you remember about me?"}' localhost:8412/message
{"text": "You have a cat named Biscuit and you prefer tea over coffee.", ...}
```

That answer came from `gemma4:12b`, with the owner's facts in the same
Smritikosh and out of reach of Priya's key. Someone with no key in
`memory.json` gets no memory, and the owner sees one line saying so
([notes/37](notes/37-their-own-memories.md)).

**An account you made yourself.** To give someone a Smritikosh account
you made in its dashboard: sign in as them, make a key under **Settings →
API keys** (shown once), and add `"<their id>": {"user": "<the account's
name>", "key": "sk-smriti-…"}` to `memory.json`. It is read again on every
turn, so there's no restart. Always their own key, never an admin's: a
key opens only its own account's memories, and that is the wall between
two people.

### What they said in passing

People rarely say "remember this". They mention it. Try it with the
greeter remembering, as the guest:

```bash
dvara say --actor guest --agent greeter "I just moved to Pune, and I work night shifts as a nurse. Any tip for a sleepy 7am dog walk?"
dvara say --actor guest --agent greeter "/new"
```

The answer to `/new` comes at once, as always (*"Starting fresh…"*: the
conversation is kept, and `/chats` lists it to go back into). The look
back over the conversation runs after it, and what the agent noticed is
printed under it, numbered:

```
Starting fresh. What we said before is kept: /chats lists it, if you want to go back. …
[new]

greeter: Looking back over the conversation we just ended, I noticed this about you:
1. Lives in Pune, India (relocated there in the recent past).
2. Works night shifts as a nurse, which shapes their daily schedule (…).
Send /remember with the numbers to keep them (/remember 1 2), or /remember all. Nothing is kept unless you do. /remember not 1 2 (or /remember none) and I won't offer those again; /remember declined shows what you turned down.
```

On Telegram, or the home page's chat, the list comes as a message of
its own a little after *"Starting fresh"*, so you can start the next
conversation straight away. If it noticed nothing, nothing is sent
([notes/51](notes/51-starting-over-at-once.md)). That list is one call
to the agent's own model, on the guest's allowance, and it shows in
`dvara runs` as `looked_back`. Nothing is
kept yet. Keep the first and look:

```bash
dvara say --actor guest --agent greeter "/remember 1"
dvara say --actor guest --agent greeter "/memory"
```

```
What I remember about you (1):
#1  Lives in Pune, India (relocated there in the recent past).
Send /memory forget ID to remove one (/memory forget 1).
```

The second one isn't something to keep? Turn it down, and the next
`/new` won't list it again:

```bash
dvara say --actor guest --agent greeter "/remember not 1"
```

```
I won't offer these again:
- Works night shifts as a nurse, which shapes their daily schedule (…).
(A slip? /remember declined, then /remember undo 1.)
```

(It's number 1 now: keeping the first moved it up. `/remember none`
turns down everything waiting.)

Turned down the wrong one? Numbers move as you keep things, so it
happens. See what you turned down, newest first, and take one back:

```bash
dvara say --actor guest --agent greeter "/remember declined"
dvara say --actor guest --agent greeter "/remember undo 1"
```

```
You turned these down, so I don't offer them again (1, newest first):
1. Works night shifts as a nurse, which shapes their daily schedule (…).
Send /remember undo 1 to take one back: it goes back on your list, and /remember keeps it from there.

Back on your list (not kept yet):
- Works night shifts as a nurse, which shapes their daily schedule (…).
Send /remember to see the 1 waiting, and /remember N to keep one.
```

Undo doesn't keep it: it's back on the list, and `/remember 1` keeps it.
On Sarathi's home page the **Turned down** button shows the same list,
with an **Undo** beside each ([note 68](notes/68-what-you-turned-down.md)).

`/memory forget 1` takes it back. Mid-conversation, what the agent
notices joins the same list, and the answer gets one line saying so.
On Telegram both words are in the `/` menu of an agent that remembers
([notes/38](notes/38-what-they-said-in-passing.md)). On Sarathi's home
page they are behind the + and in the `/` list, the same list
(`GET /web?actor=…&after=0` carries it as `words`). There, a look
back's notice also has **Keep** and **No** beside each fact, which do
what `/remember 1` and `/remember not 1` do, by the fact's words. Try
the button's road from here:

```bash
# a Dvara serving with --web (as Sarathi starts it, on 8770)
curl -s -H "Authorization: Bearer $DVARA_TOKEN" -H 'Content-Type: application/json' \
  -X POST localhost:8770/web/remember \
  -d '{"actor":"guest","agent":"greeter","keep":["Has a cat called Biscuit"]}'
```

```
{"said":"Kept:\n- Has a cat called Biscuit","waiting":[]}
```

Press it again and it says *"That's already answered: nothing from this
notice is waiting any more."* It never keeps whichever fact moved into
that number ([notes/80](notes/80-one-menu-and-a-keep-button.md)).

On Telegram the same notice comes with **Keep 1** / **No 1** for each
fact (just **Keep** / **No** for one), and **Keep all** / **None of
these** for several. Pressing one answers in the chat and takes away the
buttons of what is no longer waiting. On a phone, each fact comes as
its own ntfy notification with **Keep**, **No** and **Keep all** (§22). Each button carries a short mark of its fact's words, not
the fact's number, so a notice pressed tomorrow keeps that fact or says
it's gone ([notes/81](notes/81-keep-on-every-road.md)).

**`/memory` says the agent doesn't keep memories?** Its package has no
`[memory]` table: add the two lines above to that agent's `agent.toml`.
The words work from the next message. Telegram's `/` menu is sent when
the bot starts (and the home page's when the page is opened), so restart Dvara for the menu to show them (`sarathi
down && sarathi up`, or `systemctl --user restart sarathi-dvara` on
Sarathi's Podman road), then reopen the chat.

## 21 · While nobody is writing

Nobody sends `/new` on Telegram, so a look back that waits for it never
comes. And a sign-in that ran out on Sunday is found on Tuesday, when
somebody needs it. `serve` and `telegram` now do two things on their own.

**A quiet conversation is looked back over.** Talk to the remembering
greeter from §20, then leave it for 30 minutes. You get a message,
on Telegram, on the page, and on the phone if §22 is set up:

```
greeter: Looking back over our conversation, I noticed this about you:
1. Lives in Raleigh (near RDU airport).
2. Works night shifts at a hospital.
Send /remember with the numbers to keep them (/remember 1 2), or /remember all. Nothing is kept unless you do. /remember not 1 2 (or /remember none) and I won't offer those again; /remember declined shows what you turned down.
```

The conversation is still there: carry on as before. It happens once
until you write again, and if the look back found nothing, you get no
message. One exception: if the agent kept something itself while you
talked (next paragraph), the look back tells you what it already has:

```
greeter: Looked back over our conversation: nothing new to offer. Already kept while we talked:
- Lives about a 12-minute drive from RDU airport (Raleigh–Durham), a proximity that shapes airport pickup/timing.
(/memory lists them with their numbers.)
```

**On `yolo`, the agent keeps things without asking, and says so.**
Your permission mode decides whether the agent's `remember` asks first,
as it does for any other tool. With `permissions = "yolo"` it doesn't
ask. The answer then ends with a line naming what it kept and how to
take it back:

```
(Kept about you: Lives about a 12-minute drive from RDU airport (Raleigh–Durham), a proximity that shapes airport pickup/timing. -- /memory forget 1 to undo.)
```

Send `/memory forget 1` if it shouldn't have. On Sarathi's home page
the same thing is a chip under the answer, *🔖 Kept about you: …*, with
an **Undo** button, and at the puck the agent just adds *"I've also
kept that about you."* ([notes/77](notes/77-kept-and-told.md)). To wait longer, start with `--quiet-for 120` (minutes); `0`
looks back only at `/new`.

**Every sign-in is checked once a day.** A few minutes after it starts,
and then daily, Dvara runs `setu check` in every Setu folder it reads.
If Google refused one of yours, you're told once:

```
Your gmail sign-in (priya@example.com) stopped working on 2026-10-12: the site refused it. Send /connect gmail as work to sign in again.
```

Send exactly that and sign in (§16). A folder the owner shared is told
to whoever may manage it from the chat (`setu_manage`), or else is a
line on Dvara's log. You can try the same check by hand:

```
setu check          # each sign-in: ok, SIGN-IN EXPIRED (and the fix), skipped
```

`--check-sign-ins 6` checks every six hours; `0` never
([notes/39](notes/39-while-nobody-is-writing.md)).

## 22 · A notice on their phone

A person who doesn't use Telegram found a schedule's answer only when
they next opened the page. With an ntfy server in the house, every
notice also reaches the ntfy app on their phone.

Start one (it's a single program: <https://docs.ntfy.sh/install/>, or
Podman), then point Dvara at it:

```
podman run -d --name ntfy -p 192.168.1.44:8793:80 docker.io/binwiederhier/ntfy:v2.11.0 serve
DVARA_TOKEN=... dvara --root examples/agents --actors examples/actors.toml \
      --ntfy http://192.168.1.44:8793 serve --port 8798 --web
```

Each person has their own topic, which nobody can guess:

```
$ curl -H "Authorization: Bearer $DVARA_TOKEN" "localhost:8798/web/push?actor=owner"
{"topic":"dvara-owner-4d9c1cb86bb148fa","key":"BP…","devices":[]}
```

On the phone: install ntfy, press +, turn on *Use another server*, and
enter `http://192.168.1.44:8793` and that topic. Send a notice
(`POST /notify` as in §19) and it shows on the phone. On an iPhone it
shows only when the app is opened, unless the server wakes it through
ntfy.sh: add `--base-url http://192.168.1.44:8793 --upstream-base-url
https://ntfy.sh` after `serve`, and in the app set **Settings → Default
Server** to that same address before adding the topic. ntfy.sh learns
only that a message came, never its words. You won't usually
type any of this: with Sarathi, `sarathi dvara --ntfy` starts the server,
and each person finds their server and topic under **Notices on this
device** on the home page.

**Without ntfy, in the browser itself.** The `key` above is for that: a
page asks its browser for notices with it, and hands what the browser
answers to `POST /web/push/device`. Dvara sends a first notice at once
(*Notices will arrive here.*) and keeps the browser only if that worked.
From then on a notice shows on that computer or phone with the page
closed. Sarathi's home page has the button, under **Notices on this
device**. Two limits are the browser's own: the page must be on https, or
on the computer Dvara runs on; and notices pass through the browser
maker's server, encrypted, so it can't read them
([notes/91](notes/91-a-notice-in-a-browser.md)).

With `--ntfy-click` set to the home page's address, a skill offered
(§24) arrives with **Keep** and **Not now** under it. Press one on the
phone: the notification goes, and the chat on the home page shows the
answer. The button carries no password, only a mark made for that one
offer, so anyone reading the notice can do no more than press it. A
notification with buttons carries no link to the home page, so tapping
it opens the ntfy app, where the buttons are; on an iPhone they also
show when you long-press the notification. A routine's question
(`/routines`) comes with its Yes and No, or its choices, the same way;
one that takes typed words can't be answered in ntfy.

What a look back noticed (§21) comes with buttons too, one
notification for each fact, since ntfy shows three buttons at most:

```
greeter noticed this about you (2 of 3):
Works night shifts as a nurse at WakeMed …
[ Keep ]  [ No ]  [ Keep all ]
```

**Keep** and **No** answer that fact alone; **Keep all** keeps every
fact the look back listed. Only the first notification makes a sound,
so three facts are still one buzz. One fact gets just **Keep** and
**No**. The answer, *Kept: …*, comes to the phone as a notice of its
own. A notification whose fact you already answered (from another
one, the page or Telegram) says *already answered* when pressed
([notes/81](notes/81-keep-on-every-road.md)).

The phone hears notices while it can reach your house, which means home
Wi-Fi, or anywhere your own Tailscale reaches. An iPhone shows them when
the app is opened ([notes/40](notes/40-a-notice-on-their-phone.md)).

## 23 · Your files, from a page

Everything in this tutorial that meant editing `actors.toml`,
`policy.toml` or an agent's `agent.toml` can be done by a program
instead. `dvara settings` is what Sarathi's home page uses, and you can
use it too:

```
$ echo '{"agents": ["greeter"], "setu": "own", "telegram": ["8675309"], "max_usd_per_day": 0.5}' \
    | dvara --actors examples/actors.toml settings person priya
{"ok": true, "person": {"id": "priya", "agents": ["greeter"], "setu": "own", ...}}
```

Open the file: Priya's table is at the end, and every line above it,
comments included, is as it was. The file before is beside it as
`actors.toml.bak`. Now try one Dvara wouldn't load:

```
$ echo '{"telegram": ["@priya"]}' | dvara --actors examples/actors.toml settings person priya
{"ok": false, "error": "a Telegram id is a number (the bot shows it), not '@priya'"}
```

Nothing was written. The same goes for rules (`settings rules`, a JSON
list), an agent (`settings agent greeter` with `{"tables": {"memory":
{"via": "local"}}}`), and a whole file (`settings text actors`, the file
on stdin). `settings show` prints everything as JSON. With Sarathi,
you'll use **Settings** on the home page instead
([notes/41](notes/41-the-owners-files-from-a-page.md)).

## 24 · Seeing the work

A turn shows what it is doing while it runs, on every channel. Give an
agent a job of several steps and watch:

* **On a page** (Sarathi's home page, through `serve --web`): each step
  appears as a line under the agent's name, `✓ bash: $ wc -l people.csv`,
  and then the answer word by word. Once it's answered, each tool sits
  folded above the answer, with what it was given and what came back. A
  voice note's words show on the person's own message as soon as they're
  heard.
* **On Telegram**: a *Working…* message lists the last few steps, is
  updated every few seconds, and goes away when the answer arrives.
* **Over HTTP**: add `"stream": true` to `POST /message` and the answer
  comes back as one JSON object a line, ending in the usual reply:

```
$ curl -sN -H "Authorization: Bearer $DVARA_TOKEN" \
    -d '{"actor":"owner","agent":"greeter","thread":"t","text":"hi","stream":true}' \
    localhost:8765/message
{"kind": "text", "text": "Hello"}
{"kind": "text", "text": "! How can I help?"}
{"kind": "reply", "text": "Hello! How can I help?", "ok": true, ...}
```

A step shows the tool and what it was asked to do, never what it read.

**Skills.** Give a package skills (`[skills] enabled = true` in its
`agent.toml`). When a job takes four steps or more, the agent looks at
it after answering, writes down how it was done, tests that, and offers
it:

```
I could keep what I just did as a skill, so next time it's one step:

csv-people-report — Generates a short Markdown report ... from a name,age CSV.
Test: passed

Send /skills keep 080a to keep it, or /skills drop 080a.
```

Telegram, a page's chat, the home page's 🔔 **Notices** and the ntfy
notice on a phone show **Keep** and **Not now** buttons too. A kept
skill is saved in that person's own folder for that agent, so nobody
else's agent changes. Ask for the same job again and the agent uses it.
A shorter job isn't looked at by itself; send `/learn` after it and the
same offer comes for it. `/skills` lists theirs, how each has done, and what is waiting;
`/skills forget NAME` removes one. Besides their own, an agent has only
its package's skills: folders you put in its `skills/` (for example
`agents/minder/skills/check-orders/SKILL.md`), there for everyone who
uses it. Skills in `~/.yantra/skills` on this computer (what you keep on
Yantra's own page) are not used here, not even in your own chat; copy
one into the package's `skills/` to share it. The look is a run of its own in
`dvara runs` (`looked_for_skill`), paid from the person's allowance.
`YANTRA_LEARN=off` stops the looks.

Some jobs are easier to walk through one step at a time. A **lesson**
does that, in one of two ways. Pick the one the person will actually do:

| | `/learn start …`: you **tell** | `/learn watch …`: you **show** |
|---|---|---|
| Who touches the phone | **the agent**; you don't | **you**; the agent doesn't |
| What you send | each step, as a message ("open Coinbase", "tap Portfolio") | **next**, after you've done each step yourself |
| What the agent does | carries out that one step, says what's on the screen, asks what's next | looks at what changed and says what it thinks you did ("I think you opened Coinbase"); you correct it if it's wrong |
| Good for | jobs you can describe in words | jobs easier to do than to describe |

Telling:

```text
you:   /learn start send a WhatsApp message
agent: I'm ready. What's first?
you:   open WhatsApp
agent: WhatsApp is open on the Chats list. What's next?
you:   tap Mom
agent: Mom's chat is open. What's next?
you:   /learn done
agent: Writing down what you taught me (2 step(s)) as one skill. I'll send it to you to keep.
```

The offer comes with **Keep** and **Not now**, like any other. While a
lesson is open, the agent does only the step it's told and no skill is
offered after each one.

Showing (the person does each step on their phone):

```text
you:   /learn watch check my Coinbase portfolio value
agent: I'm watching. Do the first step and say "next".
you:   next
agent: I think you opened Coinbase. Am I right?
you:   yes. next
agent: I think you opened your portfolio. Am I right?
you:   /learn done
```

A skill taught on one phone is written for both. It opens the app by
its name, not through the folder that was tapped, and it says which
phone it was taught on, so a screen that looks different on the other
phone isn't a surprise (Yantra's notes/133).

`/learn stop` drops a lesson, and so does `/learn clear`. On Sarathi's
home chat, the **Teach** button starts one without typing: pick *Tell
it* or *Show it* and write what it's for. A bar then shows the open
lesson with **Done** and **Stop**, even one started on Telegram.

**Don't mix them up.** `/learn start` learns only the steps you *type*
and it carries out. Steps done by hand on the phone during it aren't
seen, so `/learn done` finds nothing. If you'll touch the phone, use
`/learn watch`. `/learn done` on a lesson nothing was taught in says so
and keeps the lesson open.

**Fixing its mistakes.** The agent will sometimes get a step wrong.
In a `watch` lesson it only *guesses* what you did from the screen, and
an iPhone gives it nothing but two screens to compare. You fix it the
same way at every point, in your own words:

```mermaid
flowchart TD
    S["/learn start … (you tell)<br/>or /learn watch … (you show)"] --> STEP
    STEP["A step<br/>tell: you type it, the agent does it<br/>show: you do it, then send next"] --> SAYS["The agent says what happened<br/>(or what it thinks you did)"]
    SAYS --> OK{"Right?"}
    OK -- yes --> MORE{"More steps?"}
    OK -- "no" --> FIX["Say so in your own words<br/>'No, I tapped Battery, not Wi-Fi'<br/>'That's wrong, go back'"]
    FIX --> MORE
    MORE -- yes --> STEP
    MORE -- "it's gone off the rails" --> STOP["/learn stop, then start again"]
    MORE -- "no, that's the job" --> DONE["/learn done:<br/>the skill is written and shown to you"]
    DONE --> READ{"Does it read right?"}
    READ -- yes --> KEEP["Keep"]
    READ -- "a step is wrong" --> EDIT["Edit it first (terminal: e, Yantra's page: the text box)<br/>or Not now, and teach it again"]
    KEEP --> NEXT["Next time it follows the skill"]
    NEXT -- "a step stopped working" --> UPD["It finishes another way<br/>and offers to update the skill"]
```

* **It guessed wrong** ("I think you typed 'uni'", when that word was
  already there): reply with what really happened, as your next
  message: *"No, I tapped the Google folder, then Gmail. 'uni' was
  already there."* Your correction becomes part of the lesson. The
  write-up reads your words next to the steps, so the skill follows what
  you said, not its guess. In a real lesson a correction like that one
  turned "clear the box" into "clear the box *only if* old text is in it".
* **It did the wrong thing, or more than you said** (a `start` lesson):
  *"That's wrong, go back"* or *"Stop, only do the step I say."* Steps it
  took back are left out of the skill.
* **It went quite wrong:** `/learn stop`, then start again. Nothing is kept.
* **Before saving**, read the skill it shows you. On Telegram and the home page's chat it comes with **Keep** and **Not now**; if a step is wrong, press **Not now** and teach it again.
* **After saving**, `/skills forget NAME` removes it, if it was wrong after all. If a step stops working later, the agent finishes another way and offers *"I could update the skill …"*, with **Keep** and **Not now** again.
* A Send, a Pay or a password still waits for the person's yes every time the skill runs.

A new `/learn start` replaces a lesson
that's still empty. `/new` and `/chats N` drop an open lesson, since
the conversation that told the agent it was being taught is gone.
`/learn stop` drops one too ([notes/49](notes/49-a-job-taught-step-by-step.md)).

**`/tools`, `/schedules` and `/watches`.** `/tools` lists what the agent
could use on your last message, grouped by where each tool came from.
`/schedules` lists your schedules from Samay (with `--samay`), and
`/watches` your watches from Prahari (with `--prahari`), numbered, each
under its name with what you asked for, in your words. None
is a turn, so they cost nothing. `/watches every 2 6h` changes how often
your second watch looks (Prahari won't go under 5 minutes).

You can change a few things straight from the chat, too:

```
/schedules when 1 at 08:00        your first schedule now runs at 8
/schedules does 1 the weather and my calendar
/watches when 2 above 80          your second watch now waits for above 80
```

The schedule stays the same schedule: its past runs and the tools it may
use are kept. A watch's name and words move with its number, so *Cool
the guestroom above 70* becomes *…above 80*. Its next look starts fresh.
Anything else about a schedule or a watch, ask the agent; to change what
an agent may use, change its package
([notes/42](notes/42-seeing-the-work.md), [notes/84](notes/84-changed-from-the-chat.md)).

If the owner changes your `zone` because you moved, your schedules move
with you: "every day at 8" is 8 where you are now, and you get a line
saying which ones moved
([notes/74](notes/74-their-schedules-move-with-them.md)).

## 25 · A watch asked for in the chat

A schedule does something at a time. A *watch* waits for something to
happen: *"tell me when ALAB drops under $50"*, *"tell me when a mail
from the bank comes"*. With [Prahari](https://github.com/kunwarmahen/prahari)
installed, `--prahari` lets your agent offer one. Prahari looks with no
model, one tool call every so often, and the agent wakes only when the
thing happens.

```bash
export PRAHARI_DVARA_URL=http://127.0.0.1:8765 PRAHARI_DVARA_TOKEN=$DVARA_TOKEN
dvara --ask --prahari /path/to/prahari serve --port 8765 --telegram helper
#   dvara: watches through prahari 0.1.0 (/path/to/prahari) for everyone; it is watching
```

Ask *"tell me when a mail from alerts@bank.example arrives"*. The agent
picks a tool it has that reads (a Gmail search), tries it once, tells
you what it sees now, and asks. The card in your chat says the exact
call it will run and how often, in capitals if that call isn't
read-only, then when it tells you, and what happens then. When the mail
comes, you get a line in this chat.

**Each person's own.** Anyone in your people list can ask for a
watch, and its looks are made as them: Dvara builds their agent with
their own accounts and runs the one call, with no model (`POST /call`).
So when Asha asks to hear about her bank's mail, it's Asha's inbox that
is searched, never yours. To keep watches to a few people, add
`--prahari-for mahen,asha`. Like schedules, it's off unless you turn it
on; a scheduled turn gets no watch tools at all (schedules it may only
read, section 28); and a package with `[tools] allow` must
list `mcp__prahari__*` (the tool picker calls it *Watches (Prahari)*). A
watch that fires with work to do runs here as its person, and Dvara's
page labels it `prahari` ([notes/55](notes/55-a-watch-for-one-person.md),
[notes/56](notes/56-a-look-as-them.md)).

Your phone can tell Prahari itself: an Android phone's WhatsApp
notification, through MacroDroid, knocks on Prahari's inlet, and a
watch that listens decides. Each person's phone uses their own key,
which their agent gives them when asked ("where does my phone send
to?"), so their notifications reach only their watches. The steps are
in Prahari's README.

## 26 · Limits for a child

Money and waiting had limits already (sections 5 and 7). The short way
is one word, and the questions come to you (the `--owner`):

```toml
[actor.anya]
role = "child"     # 07:00-21:00, 60 messages and $1.00 a day, changes asked of you
```

`role = "guest"` is a visitor: read only, 30 messages and $0.25 a day.
Anything you write beside the role wins (notes/87). Box by box, for a
child you want three more limits, none of them in dollars:

```toml
[actor.kid]
permissions       = "ask"           # changes are questions...
approver          = "owner"         # ...put to you, not to them
hours             = "07:00-21:00"   # when their agents answer
max_turns_per_day = 40              # messages a day
```

**Hours** are on their clock (this computer's, unless they have a
`zone`, below) and may run past midnight
(`"22:00-06:00"`). They bound a schedule of theirs too: a schedule is the
easiest way round a bedtime. Outside them:

```
I'm not answering now -- your hours here are 07:00-21:00. Ask again after 07:00.
```

**Messages a day** count what they sent that reached an agent. A
refusal, a schedule's run and a chat word like `/memory` don't count, so
a child at the limit can still come back under it tomorrow:

```
That's all 3 messages for today. They come back at midnight UTC; ask
whoever looks after this for more if it can't wait.
```

**An approver** gets their questions. When the kid's agent wants to write
a file (or spend, or change something after reading an email), the
question comes to *your* Telegram, saying whose agent is asking:
`For kid: NEW FILE homework.txt`. The kid can't answer it, and if
nobody does, it's refused rather than held. Their `permissions` still
decides whether there's a question at all, so set it to `"ask"`
([notes/61](notes/61-limits-for-a-child.md)).

**Someone far away.** A child at university, a parent on holiday:
give them their own clock.

```toml
[actor.raj]
zone = "Europe/London"
```

Their agent is told the time where they are, their "every day at 7" runs
at 7 their time (the card ends `(Europe/London)`), and their hours open
and close on it. In this tutorial's run, with `zone = "Asia/Kolkata"` and
this computer on New York's Saturday evening:

```
$ dvara say --actor away --agent minder "What time is it for me right now?"
Sunday, 3:52 AM
```

A name that isn't a zone (`IST`, a typo) stops the file loading, rather
than quietly meaning this computer's clock. On Sarathi's home page it's
**Their time zone** under Settings → People
([notes/66](notes/66-their-own-clock.md)).

## 27 · What everyone in the house knows

Each person's memories are theirs (section 20). Some facts are true for
everyone: the wifi, bin day, where the spare key is. Start Dvara with
`--owner YOUR_ID` (Sarathi does), and from your own chat, with any agent:

```
/remember for everyone The wifi is called Banyan and the password is on the fridge.
Kept for everyone's agents: The wifi is called Banyan and the password is on the fridge.
```

When someone else says it, it's an offer. You get it with its number,
and keep it or not:

```
kid offers this for everyone's agents to know:
"bins go out Tuesday night"
/household yes 1 to keep it, /household no 1 to not.
```

`/household` lists them (and, for you, the offers); `/household forget
N` takes one away. Every agent is shown them whole in every turn, even
one that keeps no memories. Then the kid, in a fresh chat with the
greeter, on `gemma4:12b`:

```
What is our wifi called, and which night do the bins go out?
The wifi is called Banyan and the bins go out Tuesday night.
```

They're kept in `<state>/household.json` (yours alone), at most 40, each
under 300 characters. At this computer it's `dvara household add …`; on
Sarathi's home page, Settings → **Household**
([notes/62](notes/62-what-everyone-knows.md)).

## 28 · A morning brief

`examples/agents/morning` reads everything you've connected, read only,
and writes one short message: mail worth reading, today's calendar,
your positions, your to-dos, the phone's battery and missed calls, and
how last night's tests went. Copy it into your agents folder (Sarathi:
Settings → Agents → new agent from the `morning` example), start Dvara
with `--samay`, and tell it:

```
Send me my morning brief on weekdays at 7:30.
```

It reads the schedule back and asks; say yes and the card in your chat
makes it. Each weekday Samay runs it as you, and the brief arrives in
this chat. "Brief me now" writes one straight away.

Two things make it work on a schedule. The phone part is Sparsh's
`phone_status`, read with no tap, so the run doesn't wait for the
phone or ask you to unlock it. And a scheduled run may *read* Samay
(never make a schedule), so the brief can see last night's tests. On the
emulator with a missed call and the battery at 23%, on
`qwen3.8-64k:latest`:

```
**Phone**
- Battery at 23% and not charging overnight — plug it in.
- 1 missed call from 5550100.
```

Use `qwen3.8` or a cloud model for it: `gemma4:12b` makes up tools for
the parts you haven't connected ([notes/63](notes/63-a-morning-brief.md)).

## 29 · Answers read aloud

Send a voice note (Telegram's microphone, or 🎤 on the page) and the
answer comes back twice: the words first, as always, then the same
answer as a voice note. It's made on this computer by Piper, a small
voice model, so nothing leaves the house to be spoken. Install it once:

```
pipx install piper-tts
mkdir -p ~/.local/share/piper/voices && cd ~/.local/share/piper/voices
curl -LO https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx
curl -LO https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json
```

(Sarathi's image has both already.) Then, in the chat:

```
/voice
#   I read an answer aloud when you send me a voice note, in
#   en_US-lessac-medium (English). Voices here: 1. en_US-lessac-medium
#   (English). Send /voice off, /voice when-spoken or /voice always to
#   change when, and /voice use N for another voice.
/voice always
#   From now on, I read every answer aloud, and what I send you unasked.
```

`always` reads every answer, typed or spoken, and what's sent to you
unasked: a schedule's answer, the morning brief. `off` never. Without
Piper, `/voice` says so, and the answers stay words. You can set a
person's default in the actors file with `speak = "always"` (or
`"off"`); their own `/voice` wins.

**Another language, another voice.** Put a second voice beside the
first, a Hindi one say:

```
cd ~/.local/share/piper/voices
curl -LO https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/hi/hi_IN/pratham/medium/hi_IN-pratham-medium.onnx
curl -LO https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/hi/hi_IN/pratham/medium/hi_IN-pratham-medium.onnx.json
```

(Sarathi: `sarathi dvara --voices en_US-lessac-medium,hi_IN-pratham-medium`
does this.) Now an answer written in Hindi is read in the Hindi voice,
and an English one in the English voice, whoever asked. To hear
everything in one voice of your own:

```
/voice
#   I read every answer aloud, and what I send you unasked, in
#   en_US-lessac-medium (English). Voices here: 1. en_US-lessac-medium
#   (English); 2. hi_IN-pratham-medium (Hindi). ...
/voice use 2
#   From now on, I read to you in hi_IN-pratham-medium (Hindi). An answer
#   in another language is read in a voice for it, when there's one here.
```

`voice = "hi_IN-pratham-medium"` in the actors file sets it for someone.
An answer in a language with no voice here isn't read at all (an English
voice can't say Hindi words); the log says which voice to add
([notes/65](notes/65-whose-voice-and-which-language.md)).

Code, links and tables aren't read out ("some code, in the message"),
and a long answer stops at a sentence with "The rest is in the message."
On the page every answer has **▶ Listen**, and one you asked to hear
plays by itself when it arrives ([notes/64](notes/64-an-answer-read-aloud.md)).

---

# Where to read next

Each topic, and the note that argues it:

| | |
|---|---|
| `notes/01-the-door.md` | the three nouns, the security rules, and why a daily allowance is enforced by a per-turn ceiling that shrinks |
| `notes/02-a-question-that-can-wait.md` | escalation, and why a deadline that denies belongs in the service rather than in the framework |
| `notes/03-standing-answers.md` | a rung is per turn, a rule is per call, and why patterns may widen a refusal but never a permission |
| `notes/04-the-failure-loop.md` | a bad turn becomes a case in the package that produced it — and why only a person can say a turn *answered* badly |
| `notes/05-one-person-two-channels.md` | an actor is a person, not a seat; and the allowance that silently doubled when it was not |
| `notes/06-a-number-you-can-act-on.md` | what follows an answer — and why an owner and a guest want two different numbers |
| `notes/07-four-thousand-and-ninety-six.md` | the Telegram bot: a cap measured in units nobody counts by hand, a poll loop that must not wait, and an approval that has to be a button |
| `notes/08-what-the-turn-actually-did.md` | the trajectory on a run — names and not arguments, and why the service describes a turn but will not judge one |
| `notes/09-a-process-you-walk-away-from.md` | one dvara per state directory, a roster you can edit while it runs, and the fix that would have hidden the bug |
| `notes/10-what-decided-this.md` | counting the standing answer that leaves no trace by working, and why counting by ORDER is the wrong thing to depend on |
| `notes/11-only-while-somebody-is-waiting.md` | a conversation's lock let go once nobody needs it, and not a moment before |
| `notes/12-taken-down-everywhere-it-went.md` | a question cleared off every channel it went to, once it is over |
| `notes/13-a-reply-that-is-owed.md` | after a crash, a person is told their message was not answered and will not be run again |
| `notes/14-a-days-worth-of-being-asked.md` `notes/15-where-the-waiting-shows.md` | how long a person may be kept waiting on questions in a day, and where that shows |
| `notes/16-kept-for-when-you-are-back.md` | a question nobody answered waits for the person instead of being refused |
| `notes/17-nobody-wrote-first.md` | a turn nobody typed (a schedule's), the answers given ahead of time, and a message nobody asked for |
| `notes/18-a-schedule-asked-for-in-the-chat.md` | a person's agent offering a schedule in the chat, made only with their yes on their own channel |
| `notes/19-their-own-accounts.md` | each person's own Setu sign-ins, and an agent that reaches only those, as far as its package asks |
| `notes/20-signing-in-from-the-chat.md` | `/connect`, `/accounts`, `/disconnect`: a person's own sign-in from their phone, the address pasted back to the sign-in and never to an agent |
| `notes/22-a-window-sent-to-their-phone.md` | `/connect amazon`: a browser-window sign-in streamed to the person's phone, at an address the owner chooses |
| `notes/26-the-file-itself.md` | `/files`, `/file NAME`: a person's own file from their folder, sent as itself rather than retold by the agent |
| `notes/27-your-folder-from-your-phone.md` | `setu_manage`: the owner's phone changes the owner's own folder from the chat; `/lock` stays at the computer |
| `notes/29-the-owners-page.md` | `dvara page`: the door in a browser for the owner, and why other people's words stay off it; files and schedules |
| `notes/30-do-this-on-my-phone.md` | `--sparsh` and `phone = true`: one person's phone worked from their chat, Send held for their button |
| `notes/31-their-own-page.md` | `/accounts page`: a one-time link to a person's own Setu page, and the owner's one switch |
| `notes/21-a-passphrase-only-they-know.md` | `/lock`, `/unlock`: a person's folder sealed with their passphrase, opened for the days they choose |
| `notes/37-their-own-memories.md` | each person's memories under their own name, and `--memory`: the owner's store, opened per turn with that person's own key |
| `notes/38-what-they-said-in-passing.md` | `/memory`, `/remember`: the look back at `/new`, listed and kept only on the person's word, and what is kept, theirs to see and take back |
| `notes/39-while-nobody-is-writing.md` | a quiet conversation looked back over without `/new`, and every sign-in checked daily, told once to whoever can fix it |
| `notes/41-the-owners-files-from-a-page.md` | `dvara settings`: people, rules and agents changed by a page, each checked by the code that reads it, comments kept |
| `notes/42-seeing-the-work.md` | a turn watched on every channel (words and steps, never what a tool read), skills offered behind the answer and kept in the person's own folder, `/tools` and `/schedules` |
| `notes/40-a-notice-on-their-phone.md` | `--ntfy`: notices on the ntfy app, through a server in the house, each person on a topic nobody can guess; the accounts-page button |
| `notes/43-a-box-for-each-tool.md` | the settings page's tool checkboxes: every tool an agent could have, in plain words, marked asks / runs unasked |
| `notes/44-what-they-send.md` | a picture or file the person sends: kept in their folder under `from-you/`, a picture shown to a model that can see |
| `notes/45-going-back.md` | `/chats`: what `/new` ended, kept and listed, and opened again (now every conversation: note 50) |
| `notes/50-every-conversation-kept.md` | every conversation kept as it goes, searched by its words, deleted for good |
| `notes/71-one-conversation-two-chats.md` | one conversation open on Telegram and the page at once, each taking what the other said before its turn; named and pinned |
| `notes/72-asked-less-not-never.md` | **approve all for this task** on a question asked only because of a read; `trusted` servers aren't outside text; `--ask` alone asks everything |
| `notes/77-kept-and-told.md` | on `yolo` the agent keeps a fact unasked: a *Kept about you* line under the answer, and the look back names what was already kept |
| `notes/80-one-menu-and-a-keep-button.md` | one `/` menu for Telegram and the home page (`menu.py`), and **Keep** / **No** on a look back's notice, by the fact's words (`POST /web/remember`) |
| `notes/81-keep-on-every-road.md` | Keep and No on a look back's notice on Telegram and a phone (one notification per fact there), each button carrying a short mark of its fact's words; one answer at a time for each person |
| `notes/85-who-may-do-what.md` | `dvara grants` and the page's *Who may do what unasked*: every standing yes with what it was used for; a rule's `until`, after which it asks again |
| `notes/51-starting-over-at-once.md` | `/new` answered at once, the look back behind it, and what it noticed sent as a message of its own |
| `notes/52-googles-page-in-the-window.md` | `/connect gmail` with a window address: Google's page streamed to their phone, so its return to `127.0.0.1` lands here and nothing is pasted |
| `notes/46-a-tool-from-their-skill.md` | a person's learned skill made a tool by the owner on the settings page: one test run, kept in their folder if it passed |
| `notes/47-a-voice-note.md` | a voice note heard into words before the turn by a local model that hears, and what was heard shown |
| `notes/55-a-watch-for-one-person.md` | Prahari's watches offered in the chat, each person's server started for them, and a fire run here as them |
| `notes/56-a-look-as-them.md` | `POST /call`: a watch's look made as its person, with their own accounts and no model, so watches are everyone's |
| `notes/57-a-test-of-your-own.md` | `/keep test`, `/chats test N`: a conversation kept as a test in the person's own suite, replayed each night |
| `notes/58-outside-text-asks.md` | after an email, a page or a server's answer, a change asks the person, even under a rule or a grant |
| `notes/59-a-job-a-restart-stopped.md` | every step saved; a job a restart stopped told to its person once, and `/carry` carries it on from its last step |
| `notes/60-a-run-step-by-step.md` | `/steps` and the page's **Steps**: a run's own turn, step by step; anybody else's as shape only |
| `notes/61-limits-for-a-child.md` | hours (schedules too), messages a day, and an approver the questions go to |
| `notes/62-what-everyone-knows.md` | the owner's facts for every agent in the house, shown whole; anyone may offer one |
| `notes/63-a-morning-brief.md` | a read-only brief from every account, the phone's battery with no phone job, and schedules read on a schedule |
| `notes/64-an-answer-read-aloud.md` | an answer read aloud by Piper on this machine, after the words; off, when-spoken or always, per person |
| `notes/65-whose-voice-and-which-language.md` | each person's own voice, the answer's language picking one that speaks it, and notices read aloud under always |
| `notes/66-their-own-clock.md` | a person's own time zone: the time their agent is told, their schedules and their hours on their clock |
| `notes/67-a-check-of-your-own.md` | `/doctor`: a person's own check -- accounts, schedules, watches, phones, limits -- with fixes they can use |

---

# What is deliberately not here

A feature list that only says what exists is half a map. These are
refusals and gaps, and each one is argued in the note that owns it.

* **No Slack app, and no webhook.** The Telegram bot long-polls, which
  needs no public address, no TLS and no reverse proxy. A second channel
  is an adapter and three lines of TOML, because nothing in the service
  branches on which channel a person is reachable on.
* **No per-tool policy ladder.** Tool and argument globs → allow / deny /
  ask is a real thing to want, and inventing that dialect twice is how two
  incompatible dialects are born.
* **No approve-with-edits over a channel.** The round trip is long enough
  that the edit and the thing being edited drift apart in a person's head.
  Two buttons: approve or refuse.
* **No web UI, no registry, no scheduling.** Each of these is a service
  of its own wearing this one's clothes. (A turn is watched while it runs,
  though, on every channel: §24.) Scheduling became exactly that: [Samay](https://github.com/kunwarmahen/samay), a program of its
  own. So did the owner's page (§17): `dvara page`, its own process, which
  only reads.
* **Locks are never evicted** — one `asyncio.Lock` per session key the
  process has ever served. A few hundred bytes against a correctness
  property, and the reason two dvaras may not share a state directory:
  that lock is in memory, so a second process does not see it.
* **No preferred channel, and no taking a question back.** A person
  reachable three ways gets the question three times, in no order, and
  answering on one leaves the other two sitting there — the bot edits the
  copy that was pressed, and only that one. Ranking channels
  means a second deadline inside the first; retracting means every
  adapter implements editing.
* **Two dvaras may not share a state directory.** A service is a process:
  the lock serializing one conversation and the queue of pending
  questions are in memory, so a second one is refused rather than made to
  work. `serve --telegram` is how one process does both jobs.
* **A package edited on disk changes a live conversation's next turn** —
  desirable when you are fixing a prompt, alarming when a conversation
  changes personality mid-sentence. Settled as a decision rather than left
  as a consequence: the edit applies, and the version is recorded on every
  Run, so the change appears in the ledger instead of being guessed at.
  Pinning a version per thread stays refused, because a pinned thread is
  one that does not get the prompt fix you made *because of it*.
* **Browser-window sites need a window address.** Amazon and X are
  streamed to the person's phone only when the owner says where that
  page listens; it's served from the owner's computer, which sees what
  they type ([notes/22](notes/22-a-window-sent-to-their-phone.md)).
* **A person's tokens are readable by the owner** unless they lock them.
  With `/lock` they're sealed with the person's passphrase while not in
  use; while unlocked, the key is in the service's memory, which the
  machine's owner could still reach
  ([notes/21](notes/21-a-passphrase-only-they-know.md)).

---

# The shape of it, in one page

1. **An actor is assigned, never asserted. An agent is named, never
   pathed.** Both are the same rule: nothing arriving from outside gets to
   choose what code runs or who it runs as.
2. **Permission composes as a minimum** across the package, the owner and
   the actor, so nothing anybody writes can loosen what somebody else
   allowed.
3. **"Ask" with nobody present is not a question, it is a hang** — so
   presence is modelled as a *route* rather than a setting, and with no
   route the answer is a denial that says so.
4. **A fresh agent per turn.** History is restored; identity is rebuilt
   from the package, so a fix made this morning applies this afternoon.

---

*dvara: 1355 offline tests passing. Copyright 2026 Mahen Singh, Apache
License 2.0.*
