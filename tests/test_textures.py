"""Whether textures arrive: the viewer's download counts (textureStats, 0.2.5) in `look` and `check`."""

from __future__ import annotations

from test_lookups_and_quiet import look_ready, newer, run

CDN = "asset-cdn.glb.agni.lindenlab.com"
REFUSED = "Easy_52 Server returned nothing (no headers, no data)"


def counting(w, downloads: dict, missing: int):
    """The viewer's textureStats answering with these counts (a dict the test can change between calls)."""
    state = {"downloads": downloads, "missing": missing}
    w.viewer.handlers[("IbashoAgent", "textureStats")] = lambda d: {
        "fetched_count": 773, "by_boost": {}, "biggest": [], "downloads": state["downloads"],
        "missing_count": state["missing"], "missing_by_host": {}}
    return state


def check_out(w, capsys) -> str:
    """`check`'s output (the test config has problems of its own, so it exits 1)."""
    try:
        run(w, capsys, "check")
    except SystemExit:
        pass
    return capsys.readouterr().out


def look_lines(w, capsys):
    code, out, err = run(w, capsys, "look", "--noshot")
    assert code == 0, err
    return [x for x in out.splitlines() if x.startswith("textures")]


def test_look_says_when_a_host_refuses_every_download(world, capsys):
    w = newer(world, "textureStats")
    look_ready(w)
    state = counting(w, {CDN: {"ok": 0, "failed": 140, "failures": {REFUSED: 140}}}, 88)
    lines = look_lines(w, capsys)
    assert len(lines) == 1
    assert f"none of the downloads from {CDN} came back (140 failed, most with {REFUSED})" in lines[0]
    assert "88 textures were given up on" in lines[0] and "proxy or firewall" in lines[0]
    assert look_lines(w, capsys) == []    # nothing new since
    state["downloads"] = {CDN: {"ok": 0, "failed": 152, "failures": {REFUSED: 152}}}
    state["missing"] = 95
    lines = look_lines(w, capsys)
    assert "(12 failed" in lines[0] and "7 textures were given up on" in lines[0]
    # a few come back: the host is reachable, whatever else fails
    state["downloads"] = {CDN: {"ok": 3, "failed": 170, "failures": {REFUSED: 170}}}
    assert look_lines(w, capsys) == []


def test_textures_the_host_says_it_hasnt_got_are_not_a_network_problem(world, capsys):
    w = newer(world, "textureStats")
    look_ready(w)
    counting(w, {"127.0.0.1": {"ok": 0, "failed": 16, "failures": {"Http_404 Not Found": 16}}}, 16)
    assert look_lines(w, capsys) == []
    out = check_out(w, capsys)
    assert "textures from 127.0.0.1: 0 downloads came back, 16 failed (Http_404 Not Found: 16)" in out
    assert "textures given up on: 16" in out and "proxy or firewall" not in out


def test_a_restarted_viewer_counts_from_zero(world, capsys):
    w = newer(world, "textureStats")
    look_ready(w)
    state = counting(w, {CDN: {"ok": 900, "failed": 2, "failures": {REFUSED: 2}}}, 2)
    assert look_lines(w, capsys) == []
    state["downloads"] = {CDN: {"ok": 0, "failed": 30, "failures": {REFUSED: 30}}}
    state["missing"] = 25
    lines = look_lines(w, capsys)
    assert "(30 failed" in lines[0] and "25 textures were given up on" in lines[0]


def test_check_shows_the_counts_and_says_when_a_host_is_out_of_reach(world, capsys):
    w = newer(world, "textureStats")
    counting(w, {CDN: {"ok": 0, "failed": 2838, "failures": {REFUSED: 2830, "Http_404 Not Found": 8}},
                 "bake-texture.agni.lindenlab.com": {"ok": 4, "failed": 0, "failures": {}}}, 412)
    out = check_out(w, capsys)
    assert f"textures from {CDN}: 0 downloads came back, 2838 failed ({REFUSED}: 2830, Http_404 Not Found: 8)" in out
    assert "textures from bake-texture.agni.lindenlab.com: 4 downloads came back, 0 failed" in out
    assert "textures given up on: 412" in out
    notes = [x for x in out.splitlines() if x.startswith("NOTE: no texture download")]
    assert len(notes) == 1 and CDN in notes[0] and "(2830 failed, most with Easy_52" in notes[0]


def test_check_says_what_it_cant_see(home, world, capsys):
    from conftest import write_config
    from ibasho.cli import main
    try:
        (home / "alone").mkdir()
        main(["--config", str(write_config(home / "alone").path), "check"])
    except SystemExit:
        pass
    out = capsys.readouterr().out
    assert "daemon down" in out
    assert "textures: whether they arrive can't be seen from here until the viewer is in world" in out
    assert "NOTE" not in out.split("daemon down")[1]
    world.connect()                       # a viewer before 0.2.5: no counts
    out = check_out(world, capsys)
    assert "daemon up" in out and "textures from" not in out
    assert "can't be seen from here" in out
