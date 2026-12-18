"""How the connection to the region fares, from the viewer's own counts (IbashoAgent linkStats, viewers from 0.2.6).

A region talks to the viewer two ways. Its UDP circuit carries movement, objects, local chat and IMs both ways, and
a ping each way every 5 seconds. Its event queue is an HTTP request the region holds open until it has something to
send; teleports, region crossings and group chat come that way and no other. The viewer logs out with "This region
may be experiencing trouble" when either stops for good: no ping answered for 100 s, or the event queue failing 16
times in a row (about 5.5 minutes of waits between tries, plus however long each try takes). The viewer counts both,
for its region and the neighbouring regions it's connected to, so `look` can say what's failing while it happens and
`check` can show the counts. Each sentence says what the counts can tell apart, and no more: a silent region with
silent neighbours could be this machine's internet or the region, so the grid's login server is asked then.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .. import __version__
from ..api import ApiError
from .common import Ctx

# Seconds with nothing from the region, or with no ping answered: pings go every 5 s, so three missed.
QUIET = 15.0
# Event queue failures in a row that make a line: one now and then is ordinary.
IN_A_ROW = 3
# Reliable messages other than chat and IMs that ran out of retries since the last look.
OTHERS_LOST = 3
# What a person would have seen, by the message's name: one, several.
WORDS = {"ChatFromViewer": ("chat message", "chat messages"),
         "ImprovedInstantMessage": ("IM or offer", "IMs or offers")}
LOGIN = {"util.agni.lindenlab.com": "https://login.agni.lindenlab.com/cgi-bin/login.cgi",
         "util.aditi.lindenlab.com": "https://login.aditi.lindenlab.com/cgi-bin/login.cgi"}
USER_AGENT = f"Ibasho/{__version__} (+https://github.com/studio-quire/ibasho)"


def stats(ctx: Ctx) -> dict | None:
    """The viewer's link counts, or None (not in world, or a viewer before 0.2.6)."""
    api = ctx.api
    if not api.has_op("IbashoAgent", "linkStats"):
        return None
    try:
        st = api.op("IbashoAgent", "linkStats", {}, timeout=5)
    except ApiError:
        return None
    return st if isinstance(st.get("region"), dict) else None


def login_url(cfg) -> str:
    return cfg.login_uri or LOGIN.get(cfg.grid_arg, "")


def _ask(url: str) -> bool:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        urllib.request.urlopen(req, timeout=5).close()
    except urllib.error.HTTPError:
        pass                                    # it answered
    except (urllib.error.URLError, OSError, ValueError):
        return False
    return True


def login_answers(ctx: Ctx, max_age: float = 60) -> bool | None:
    """Whether the grid's login server answers from this machine (asked at most once a minute), or None if there's
    no login URL to ask."""
    url = login_url(ctx.cfg)
    if not url:
        return None
    path = ctx.state_file("link.probe")
    try:
        last = json.loads(path.read_text())
    except (OSError, ValueError):
        last = {}
    if last.get("url") == url and 0 <= time.time() - float(last.get("t", 0)) < max_age:
        return bool(last.get("ok"))
    ok = _ask(url)
    path.write_text(json.dumps({"url": url, "t": time.time(), "ok": ok}))
    return ok


def _dur(s: float) -> str:
    s = max(0.0, float(s))
    if s < 90:
        return f"{s:.0f} s"
    return f"{s / 60:.0f} min"


def _udp(r: dict) -> dict:
    return r.get("udp") or {}


def _eq(r: dict) -> dict:
    return r.get("event_queue") or {}


def _heard(r: dict) -> bool:
    u = _udp(r)
    return bool(u.get("circuit")) and float(u.get("quiet_s", 1e9)) < QUIET


def _answers_pings(r: dict) -> bool:
    u = _udp(r)
    return bool(u.get("circuit")) and float(u.get("ping_answered_s", 1e9)) < QUIET


def _eq_failing(r: dict) -> bool:
    q = _eq(r)
    return q.get("state") == "gave_up" or int(q.get("in_a_row", 0)) >= IN_A_ROW


def _eq_answering(r: dict) -> bool:
    q = _eq(r)
    return q.get("state") == "polling" and int(q.get("in_a_row", 0)) == 0 and int(q.get("answers", 0)) > 0


def _cut_short(q: dict) -> bool:
    """The last failure came from the HTTP library (nothing usable returned, no status) after the request had been
    held a while: what something on the way closing long-held requests does. The region itself answers a held
    request it has nothing for with a status."""
    failure = str(q.get("last_failure", ""))
    return failure.startswith(("Easy_", "Multi_")) and float(q.get("last_failure_held_s", 0)) >= 5


def _lost(lost: dict[str, int]) -> tuple[list[str], int]:
    words = [f"{n} {WORDS[k][n != 1]}" for k, n in sorted(lost.items()) if k in WORDS and n > 0]
    return words, sum(n for k, n in lost.items() if k not in WORDS and n > 0)


def assess(st: dict, lost: dict[str, int], probe, since: str = "") -> str | None:
    """A sentence on what's failing, or None when the link to the region is healthy. `lost`: the region's reliable
    messages that ran out of retries (since the last look, for `look`), by name; `probe`: asks the grid's login
    server (True, False or None), called only when nothing else can tell this machine's internet from the region."""
    region = st["region"]
    name = region.get("name") or "the region"
    u, q = _udp(region), _eq(region)
    quiet = float(u.get("quiet_s", 0))
    unanswered = float(u.get("ping_answered_s", 0))
    gives_up = float(u.get("gives_up_s", 100))
    silent = not u.get("circuit") or quiet >= QUIET
    deaf = not silent and unanswered >= QUIET
    words, others = _lost(lost)
    lost_bad = bool(words) or others >= OTHERS_LOST
    eq_bad = _eq_failing(region)
    if not (silent or deaf or lost_bad or eq_bad):
        return None

    neighbours = st.get("neighbours") or []
    parts = []
    if silent:
        heard = [n for n in neighbours if _heard(n)]
        answers = None
        s = (f"nothing has come from {name} for {_dur(quiet)}" if u.get("circuit")
             else f"the viewer has no connection to {name}")
        if heard:
            s += (f", while {'its neighbour is' if len(heard) == 1 else f'{len(heard)} of its neighbours are'} "
                  f"still heard: only {name} (or the way to it) is in trouble")
        else:
            answers = probe()
            others_too = ", nor from its neighbours" if neighbours else ""
            if answers is True:
                s += (f"{others_too}, but this machine reaches the grid's login server, so its internet works: {name} "
                      "(or the way to it) is in trouble")
            elif answers is False:
                s += (f"{others_too}, and the grid's login server doesn't answer either: this machine's internet looks "
                      "down, and nothing in world helps until it's back")
            else:
                s += others_too
        if u.get("circuit") and unanswered < gives_up:
            s += (f". The viewer gives up on {name} after {gives_up:.0f} s without an answered ping, in about "
                  f"{_dur(gives_up - unanswered)}, and logs out")
            if answers is not False:
                s += f"; a teleport needs {name} to answer, a relog doesn't"
        parts.append(s)
    elif deaf:
        s = (f"{name} is still sending, but hasn't answered a ping for {_dur(unanswered)}: what this viewer sends "
             "isn't reaching it")
        if any(_answers_pings(n) for n in neighbours):
            s += " (its neighbours answer theirs, so it's this region)"
        elif neighbours:
            s += " (nor do its neighbours answer theirs: outgoing traffic from this machine looks blocked)"
        s += (f". The viewer gives up on {name} after {gives_up:.0f} s without an answered ping, in about "
              f"{_dur(gives_up - unanswered)}, and logs out")
        parts.append(s)

    if lost_bad:
        what = words + ([f"{others} other message{'' if others == 1 else 's'}"] if others else [])
        listed = ", ".join(what[:-1]) + (" and " if len(what) > 1 else "") + what[-1]
        one = sum(n for n in lost.values() if n > 0) == 1
        s = f"{listed} sent to {name}{since} {'was' if one else 'were'} never acknowledged (each sent 4 times)"
        if words:
            s += (f", so most likely nobody got {'it' if one else 'them'}" if not silent
                  else f", though {'it' if one else 'they'} may have arrived and only the acknowledgement"
                       f"{'' if one else 's'} been lost")
        if not silent and not deaf:
            s += f", though {name} still answers pings"
        parts.append(s)

    if eq_bad:
        n = int(q.get("in_a_row", 0))
        s = (f"{name}'s UDP is fine (chat, IMs and movement), but its event queue" if not (silent or deaf)
             else "its event queue")
        s += f" has failed {n} times in a row"
        if q.get("last_failure"):
            held = float(q.get("last_failure_held_s", 0))
            s += f" (the last: {q['last_failure']}" + (f", {_dur(held)} after asking)" if held >= 1 else ")")
        if _cut_short(q):
            s += ": something on the way (a proxy?) may be closing requests the region holds open"
        s += ". Teleports, region crossings and group chat come only that way"
        failing = [r for r in neighbours if _eq_failing(r)]
        if any(_eq_answering(r) for r in neighbours):
            s += f"; its neighbours' event queues answer, so it's {name}'s own"
        elif failing and len(failing) == len(neighbours):
            s += "; the neighbouring regions' fail too, so it's the way to the regions rather than one region"
        if q.get("state") == "gave_up":
            s += ". The viewer has given up on it, and logs out"
        else:
            left = max(0, int(q.get("give_up_at", 16)) - n)
            est = (float(q.get("waits_left_s", 0)) + left * float(q.get("last_failure_held_s", 0))
                   - float(q.get("last_failure_s", 0)))
            s += (f". The viewer gives up after {left} more in a row, in about {_dur(est)} if they go on like this, "
                  "and logs out (\"This region may be experiencing trouble\"); a relog starts a fresh one")
        parts.append(s)
    return "; ".join(parts)


def _restarted(now: dict, before: dict) -> bool:
    return any(int(n) < int(before.get(k, 0)) for k, n in now.items()) or any(k not in now for k in before)


def news_line(ctx: Ctx) -> str | None:
    """For `look`: a line while the link to the region is in trouble, None while it's healthy. Messages never
    acknowledged count since the last look, whose counts are kept in the state folder."""
    st = stats(ctx)
    if st is None:
        return None
    region = st["region"]
    unacked = {str(k): int(v) for k, v in (_udp(region).get("unacknowledged") or {}).items()}
    path = ctx.state_file("link.last")
    try:
        last = json.loads(path.read_text())
    except (OSError, ValueError):
        last = {}
    path.write_text(json.dumps({"host": region.get("host"), "unacknowledged": unacked}))
    before = last.get("unacknowledged") if last.get("host") == region.get("host") else None
    if before is not None and _restarted(unacked, before):      # a new viewer counting from zero
        before = None
    lost = {k: n - int((before or {}).get(k, 0)) for k, n in unacked.items() if n > int((before or {}).get(k, 0))}
    since = " since the last look" if before is not None else " since the viewer started"
    line = assess(st, lost, lambda: login_answers(ctx), since)
    return f"link: {line}." if line else None


def _region_line(r: dict) -> str:
    u, name = _udp(r), r.get("name") or r.get("host") or "?"
    if not u.get("circuit"):
        return f"{name}: no connection"
    unacked = int(u.get("unacked", 0))
    return (f"{name}: last heard {_dur(float(u.get('quiet_s', 0)))} ago, ping answered "
            f"{_dur(float(u.get('ping_answered_s', 0)))} ago ({int(u.get('ping_ms', 0))} ms), {unacked} message"
            f"{'' if unacked == 1 else 's'} waiting for an answer")


def _eq_line(q: dict) -> str:
    state, answers, failures = q.get("state"), int(q.get("answers", 0)), int(q.get("failures", 0))
    if state in (None, "none"):
        return "not started"
    counts = f"{answers} answer{'' if answers == 1 else 's'}, {failures} failure{'' if failures == 1 else 's'}"
    if state == "gave_up":
        return f"given up ({counts}; the last: {q.get('last_failure', '?')})"
    if state == "ended":
        return f"ended ({counts})"
    n = int(q.get("in_a_row", 0))
    if not n:
        return f"answering ({counts})"
    held = float(q.get("last_failure_held_s", 0))
    s = f"{n} failures in a row ({counts}; the last: {q.get('last_failure', '?')}"
    s += f", {_dur(held)} after asking" if held >= 1 else ""
    if "last_answer_s" in q:
        s += f"; last answered {_dur(float(q['last_answer_s']))} ago"
    return s + ")"


def summary(ctx: Ctx, st: dict) -> tuple[list[str], str | None]:
    """For `check`: lines with the counts since the viewer started, and a note if something's failing."""
    region = st["region"]
    u = _udp(region)
    lines = [f"link to {_region_line(region)}; {int(st.get('resent', 0))} sent again in all"]
    unacked = {str(k): int(v) for k, v in (u.get("unacknowledged") or {}).items()}
    if unacked:
        lines.append("  never acknowledged (each sent 4 times): " + ", ".join(
            f"{k}{' (' + WORDS[k][1] + ')' if k in WORDS else ''}: {n}"
            for k, n in sorted(unacked.items(), key=lambda x: -x[1])))
    lines.append(f"  event queue: {_eq_line(_eq(region))}")
    neighbours = st.get("neighbours") or []
    if not neighbours:
        lines.append("  neighbouring regions: none connected")
    for n in neighbours:
        lines.append(f"  neighbour {_region_line(n)}; event queue {_eq_line(_eq(n))}")
    answers = login_answers(ctx)
    if answers is not None:
        lines.append(f"  the grid's login server ({login_url(ctx.cfg)}): "
                     + ("answers" if answers else "doesn't answer from this machine"))
    note = assess(st, unacked, lambda: answers, " since the viewer started")
    return lines, note
