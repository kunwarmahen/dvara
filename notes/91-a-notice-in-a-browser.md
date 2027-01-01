# 91 · A notice in a browser, with the page closed

Notices reached a phone through ntfy (note 40): an app to install, a
server to run, a topic to type, and for an iPhone a second server to wake
it. It works, and it is a lot to ask of someone who already has the home
page open. A browser can show a notice by itself, once the page asked.

## What happens

The page asks the browser; the browser answers with an address at its
maker's push server and two keys; the page hands them to Dvara:

```
GET  /web/push?actor=ravi     -> {"topic": null, "key": "BP…", "devices": []}
POST /web/push/device         {"actor": "ravi", "subscription": {…}}
POST /web/push/forget         {"actor": "ravi", "endpoint": "https://…"}
```

A first notice goes at once, *Notices will arrive here.*, so the person
sees it work. From then on `web-push` is one more channel for them, beside
Telegram, the page and ntfy.

## Decisions

**The words pass through somebody else's computer, sealed.** Note 40
turned the public ntfy.sh down for exactly that reason. Here there is no
other way: Chrome listens only to Google, Firefox to Mozilla, Safari to
Apple. The standard has the words encrypted for the one browser (RFC
8291), so the server in the middle learns when a notice came, its size
and which browser it is for. The test checks the sealing against the
RFC's own worked example, not against itself. Nothing is sent until a
person turns it on, on each device.

**The owner isn't named to them.** A push server wants to be told who is
sending, as an address to write to. It gets a made-up one.

**Only a browser maker's server is posted to.** The address comes from
the page, so from whoever is signed in. Taken as given, it would let
anyone in the house make Dvara knock on the router. Four makers' hosts
are allowed, over https, on the usual port, and nothing else.

**One browser, one person.** A browser signs up once, however many people
use it. The last to turn it on has it, and it is taken off the one before.
Signing out on the home page turns it off too.

**The same buttons.** Keep and Not now, and a routine's Yes and No, are
made by `push.py` with the same marks, so there is one place that decides
what a press may do. A press says `via: page`, and then the answer isn't
also sent to ntfy: the browser shows it.

## What a real browser showed

Google's server said **410, gone** to a browser it had signed up a moment
before: one fresh Chrome in three, for two to four seconds, and then took
the same post. Every test passed while some people would have been
told it didn't work. So a new device is tried for six seconds, and kept
only once a first notice was taken. After that, 410 means what it says and
the device is forgotten.

It was run with real Chrome and Google's real push server, on a scratch
house with invented people: turned on, a notice shown, one for somebody
else not shown, a button pressed, turned off. Firefox, Safari and a phone
have not been tried.

## Limits

A browser allows all this only on https, or on the computer itself. At a
house's plain http address the page says so and points to ntfy, which has
no such rule.
