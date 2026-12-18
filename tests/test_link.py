"""How the connection to the region fares: the viewer's link counts (linkStats, 0.2.6) in `look` and `check`."""

from __future__ import annotations

import pytest

from ibasho.cli import link
from test_lookups_and_quiet import look_ready, newer, run
from test_textures import check_out

CUT = "Easy_52 Server returned nothing (no headers, no data)"
# What the viewer sends as the retry waits left at the nth failure in a row: 1 + 3k s for k = n-1 .. 14
WAITS = {n: sum(1 + 3 * k for k in range(n - 1, 15)) for n in range(1, 17)}


def udp(quiet=0.4, answered=2.0, unacked=0, lost=None, circuit=True):
    return {"circuit": circuit, "quiet_s": quiet, "ping_answered_s": answered, "gives_up_s": 100.0, "ping_ms": 140,
            "unacked": unacked, "unacked_bytes": unacked * 60, "packets_in": 5000, "packets_out": 3000,
            "packets_lost": 0, "unacknowledged": lost or {}}


def queue(in_a_row=0, failure=CUT, held=18.0, ago=2.0, answers=40, state="polling"):
    q = {"state": state, "answers": answers, "failures": in_a_row, "in_a_row": in_a_row, "last_answer_s": 300.0}
    if in_a_row:
        q.update(last_failure=failure, last_failure_s=ago, last_failure_held_s=held, give_up_at=16,
                 waits_left_s=float(WAITS[in_a_row]))
    return q


def region(name="Agora", host="127.0.0.1:9400", **kw):
    return {"name": name, "host": host, "udp": kw.get("udp") or udp(), "event_queue": kw.get("eq") or queue()}


def linked(w, here: dict, neighbours: list | None = None):
    """The viewer's linkStats answering with these (a dict the test can change between calls)."""
    state = {"region": here, "neighbours": neighbours or []}
    w.viewer.handlers[("IbashoAgent", "linkStats")] = lambda d: {
        "region": state["region"], "neighbours": state["neighbours"], "resent": 12}
    return state


@pytest.fixture
def login(monkeypatch):
    """The grid's login server as the probe finds it (never the real network), and how often it was asked."""
    asked = {"answers": True, "times": 0}

    def ask(url):
        asked["times"] += 1
        return asked["answers"]
    monkeypatch.setattr(link, "_ask", ask)
    monkeypatch.setattr(link, "login_url", lambda cfg: "http://127.0.0.1:9400/")
    return asked


def look_lines(w, capsys):
    code, out, err = run(w, capsys, "look", "--noshot")
    assert code == 0, err
    return [x for x in out.splitlines() if x.startswith("link")]


def ready(world):
    w = newer(world, "linkStats")
    look_ready(w)
    return w


def test_a_healthy_link_says_nothing_in_look_and_shows_its_counts_in_check(world, capsys, login):
    w = ready(world)
    linked(w, region(), [region("Beyond", "127.0.0.1:9401")])
    assert look_lines(w, capsys) == []
    assert login["times"] == 0                  # nothing asked of the network while all's well
    out = check_out(w, capsys)
    assert "link to Agora: last heard 0 s ago, ping answered 2 s ago (140 ms), 0 messages waiting" in out
    assert "event queue: answering (40 answers, 0 failures)" in out
    assert "neighbour Beyond: last heard" in out and "the grid's login server" in out and "answers" in out
    assert "NOTE: link" not in out


def test_an_event_queue_cut_off_each_time_says_so_and_when_the_viewer_gives_up(world, capsys, login):
    w = ready(world)
    state = linked(w, region(eq=queue(in_a_row=2)))
    assert look_lines(w, capsys) == []          # one or two failures are ordinary
    state["region"] = region(eq=queue(in_a_row=6))
    [line] = look_lines(w, capsys)
    assert "Agora's UDP is fine (chat, IMs and movement), but its event queue has failed 6 times in a row" in line
    assert f"(the last: {CUT}, 18 s after asking): something on the way (a proxy?) may be closing" in line
    assert "Teleports, region crossings and group chat come only that way" in line
    # waits left 295 s, 10 more tries of 18 s, the last failure 2 s ago
    assert "gives up after 10 more in a row, in about 8 min" in line and "a relog starts a fresh one" in line
    assert "nothing has come" not in line and login["times"] == 0


def test_neighbours_tell_one_regions_event_queue_from_the_way_to_all_of_them(world, capsys, login):
    w = ready(world)
    state = linked(w, region(eq=queue(in_a_row=6)), [region("Beyond", "127.0.0.1:9401")])
    [line] = look_lines(w, capsys)
    assert "its neighbours' event queues answer, so it's Agora's own" in line
    state["neighbours"] = [region("Beyond", "127.0.0.1:9401", eq=queue(in_a_row=5))]
    [line] = look_lines(w, capsys)
    assert "the neighbouring regions' fail too, so it's the way to the regions rather than one region" in line


def test_an_answer_from_the_region_with_a_status_isnt_taken_for_a_proxy(world, capsys, login):
    w = ready(world)
    linked(w, region(eq=queue(in_a_row=4, failure="Http_500 Internal Server Error", held=0.3)))
    [line] = look_lines(w, capsys)
    assert "(the last: Http_500 Internal Server Error)" in line and "proxy" not in line


def test_a_silent_region_with_a_neighbour_still_heard_is_that_region(world, capsys, login):
    w = ready(world)
    linked(w, region(udp=udp(quiet=25, answered=27)), [region("Beyond", "127.0.0.1:9401")])
    [line] = look_lines(w, capsys)
    assert "nothing has come from Agora for 25 s, while its neighbour is still heard: only Agora" in line
    assert "gives up on Agora after 100 s without an answered ping, in about 73 s, and logs out" in line
    assert login["times"] == 0


def test_a_silent_region_alone_asks_the_login_server_to_tell_the_internet_from_the_region(world, capsys, login):
    w = ready(world)
    linked(w, region(udp=udp(quiet=40, answered=40, unacked=41)))
    [line] = look_lines(w, capsys)
    assert "nothing has come from Agora for 40 s, but this machine reaches the grid's login server, so its " \
           "internet works: Agora (or the way to it) is in trouble" in line
    assert login["times"] == 1
    look_lines(w, capsys)
    assert login["times"] == 1                  # asked at most once a minute
    (w.cfg.state_dir / "link.probe").unlink()
    login["answers"] = False
    [line] = look_lines(w, capsys)
    assert "the grid's login server doesn't answer either: this machine's internet looks down" in line
    assert "relog" not in line


def test_silent_neighbours_say_so_too(world, capsys, login):
    w = ready(world)
    linked(w, region(udp=udp(quiet=40, answered=40, lost={"ChatFromViewer": 1})),
           [region("Beyond", "127.0.0.1:9401", udp=udp(quiet=38))])
    login["answers"] = False
    [line] = look_lines(w, capsys)
    assert "nothing has come from Agora for 40 s, nor from its neighbours, and the grid's login server" in line
    # with nothing coming back, a message may have arrived and only its acknowledgement been lost
    assert "1 chat message sent to Agora since the viewer started was never acknowledged (each sent 4 times), " \
           "though it may have arrived and only the acknowledgement been lost" in line


def test_what_i_send_not_reaching_the_region_and_the_messages_it_never_acknowledged(world, capsys, login):
    w = ready(world)
    lost = {"ChatFromViewer": 1, "AgentAnimation": 1}
    state = linked(w, region(udp=udp(answered=3, lost=dict(lost))), [region("Beyond", "127.0.0.1:9401")])
    [line] = look_lines(w, capsys)              # the first look: what's been lost since the viewer started
    assert line.startswith("link: 1 chat message and 1 other message sent to Agora since the viewer started were never")
    lost.update(ChatFromViewer=3, ImprovedInstantMessage=1)
    state["region"] = region(udp=udp(quiet=0.5, answered=35, unacked=40, lost=dict(lost)))
    [line] = look_lines(w, capsys)
    assert "Agora is still sending, but hasn't answered a ping for 35 s: what this viewer sends isn't reaching " \
           "it (its neighbours answer theirs, so it's this region)" in line
    assert "in about 65 s, and logs out" in line
    assert "2 chat messages and 1 IM or offer sent to Agora since the last look were never acknowledged " \
           "(each sent 4 times), so most likely nobody got them" in line
    assert "still answers pings" not in line
    [line] = look_lines(w, capsys)              # nothing new lost, still unanswered
    assert "hasn't answered a ping" in line and "never acknowledged" not in line


def test_messages_lost_while_pings_are_answered(world, capsys, login):
    w = ready(world)
    state = linked(w, region())
    assert look_lines(w, capsys) == []
    state["region"] = region(udp=udp(lost={"ChatFromViewer": 1}))
    [line] = look_lines(w, capsys)
    assert line == ("link: 1 chat message sent to Agora since the last look was never acknowledged (each sent 4 times), "
                    "so most likely nobody got it, though Agora still answers pings.")
    state["region"] = region(udp=udp(lost={"ChatFromViewer": 1, "AgentAnimation": 2}))
    assert look_lines(w, capsys) == []          # a couple of other messages: not yet worth a line


def test_a_restarted_viewer_or_a_new_region_counts_afresh(world, capsys, login):
    w = ready(world)
    state = linked(w, region(udp=udp(lost={"ChatFromViewer": 5})))
    assert "5 chat messages sent to Agora since the viewer started" in look_lines(w, capsys)[0]
    assert look_lines(w, capsys) == []
    state["region"] = region(udp=udp(lost={"ChatFromViewer": 1}))           # fewer: a new viewer
    [line] = look_lines(w, capsys)
    assert "1 chat message sent to Agora since the viewer started" in line
    state["region"] = region("Beyond", "127.0.0.1:9401", udp=udp(lost={"ChatFromViewer": 2}))
    [line] = look_lines(w, capsys)
    assert "2 chat messages sent to Beyond since the viewer started" in line


def test_check_notes_what_is_failing_since_the_viewer_started(world, capsys, login):
    w = newer(world, "linkStats")
    linked(w, region(udp=udp(lost={"ChatFromViewer": 2, "ImprovedInstantMessage": 1}), eq=queue(in_a_row=7)))
    out = check_out(w, capsys)
    assert "never acknowledged (each sent 4 times): ChatFromViewer (chat messages): 2, ImprovedInstantMessage (IMs or offers): 1" in out
    assert f"event queue: 7 failures in a row (40 answers, 7 failures; the last: {CUT}, 18 s after asking; last " \
           "answered 5 min ago)" in out
    assert "neighbouring regions: none connected" in out
    [note] = [x for x in out.splitlines() if x.startswith("NOTE: link")]
    assert "since the viewer started were never acknowledged" in note and "failed 7 times in a row" in note


def test_a_viewer_without_link_counts_says_nothing_in_look_and_check_says_what_it_cant_see(world, capsys, login):
    world.connect()                             # a viewer before 0.2.6
    look_ready(world)
    assert look_lines(world, capsys) == []
    out = check_out(world, capsys)
    assert "link to the region: can't be seen from here until the viewer is in world (viewers from 0.2.6)" in out
    assert login["times"] == 0


def test_link_counts_before_the_viewer_is_in_a_region(world, capsys, login):
    w = ready(world)
    w.viewer.handlers[("IbashoAgent", "linkStats")] = lambda d: {}
    assert look_lines(w, capsys) == []
    assert "link to the region: can't be seen from here" in check_out(w, capsys)
    assert login["times"] == 0
