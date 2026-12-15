"""Whether the world's textures arrive, from the viewer's own counts (IbashoAgent textureStats, viewers from 0.2.5).

The world's shapes, the sky and the water come over the region's connection; textures and avatar bakes are
downloaded over HTTP from asset hosts. Where those hosts can't be reached (a proxy or firewall that lets the
region through but not them), everything draws grey and nothing else says why. The viewer counts each download by
the host it was asked of, with each failure's status, and each texture it gave up on, so `look` can say so when it
happens and `check` can show the counts.
"""

from __future__ import annotations

import json

from ..api import ApiError
from .common import Ctx

# A host none of whose downloads came back, with at least this many failing for some other reason than the host
# saying it hasn't got the texture, is reported.
FAILED = 10
# The host answering that it hasn't got the texture: a deleted or mistyped asset, not a host out of reach.
NOT_THERE = ("Http_404", "Http_410")


def stats(ctx: Ctx) -> dict | None:
    """The viewer's download counts, or None if it has none (not in world, or a viewer before 0.2.5)."""
    api = ctx.api
    if not api.has_op("IbashoAgent", "textureStats"):
        return None
    try:
        st = api.op("IbashoAgent", "textureStats", {"top": 0}, timeout=5)
    except ApiError:
        return None
    return st if isinstance(st.get("downloads"), dict) else None


def _failures(d: dict) -> dict[str, int]:
    return {str(k): int(v) for k, v in (d.get("failures") or {}).items()}


def _failed(failures: dict[str, int]) -> int:
    return sum(n for status, n in failures.items() if not status.startswith(NOT_THERE))


def _most(failures: dict[str, int]) -> str:
    status = max((s for s in failures if not s.startswith(NOT_THERE)), key=lambda s: failures[s])
    return status.strip()


def out_of_reach(downloads: dict, before: dict | None = None) -> list[tuple[str, int, str]]:
    """(host, failures, the commonest) for each host none of whose downloads came back (since `before`, if
    given) and at least FAILED failed for another reason than the host not having the texture."""
    hosts = []
    for host, d in sorted(downloads.items()):
        was = (before or {}).get(host) or {}
        ok = int(d.get("ok", 0)) - int(was.get("ok", 0))
        now, then = _failures(d), _failures(was)
        failures = {s: n - then.get(s, 0) for s, n in now.items() if n > then.get(s, 0)}
        if ok == 0 and _failed(failures) >= FAILED:
            hosts.append((host or "no host", _failed(failures), _most(failures)))
    return hosts


def news_line(ctx: Ctx) -> str | None:
    """For `look`: a line if, since the last look, some host's downloads all failed (out_of_reach). The
    viewer counts from its start; the last look's counts are kept in the state folder."""
    st = stats(ctx)
    if st is None:
        return None
    path = ctx.state_file("textures.last")
    try:
        last = json.loads(path.read_text())
    except (OSError, ValueError):
        last = {}
    downloads, missing = st["downloads"], int(st.get("missing_count") or 0)
    path.write_text(json.dumps({"downloads": downloads, "missing_count": missing}))
    before = last.get("downloads") or {}
    restarted = missing < int(last.get("missing_count") or 0) or any(
        int(d.get("ok", 0)) + int(d.get("failed", 0)) <
        int((before.get(h) or {}).get("ok", 0)) + int((before.get(h) or {}).get("failed", 0))
        for h, d in downloads.items())
    if restarted:   # a new viewer counting from zero
        before, last = {}, {}
    dead = out_of_reach(downloads, before)
    if not dead:
        return None
    gave_up = missing - int(last.get("missing_count") or 0)
    hosts = "; ".join(f"none of the downloads from {h} came back ({n} failed, most with {why})"
                      for h, n, why in dead)
    return (f"textures aren't arriving since the last look: {hosts}. {gave_up} textures were given up on and draw "
            f"grey. Something between this machine and {'that host' if len(dead) == 1 else 'those hosts'} "
            "(a proxy or firewall?) may be refusing them")


def summary(st: dict) -> list[str]:
    """For `check`: the counts since the viewer started, a line per host."""
    lines = []
    for host, d in sorted(st["downloads"].items()):
        failures = _failures(d)
        line = f"textures from {host or 'no host'}: {int(d.get('ok', 0))} downloads came back, {int(d.get('failed', 0))} failed"
        if failures:
            line += " (" + ", ".join(f"{s.strip()}: {n}" for s, n in sorted(failures.items(), key=lambda x: -x[1])) + ")"
        lines.append(line)
    if not lines:
        lines.append("textures: nothing downloaded yet (or all of it from the cache)")
    lines.append(f"textures given up on: {int(st.get('missing_count') or 0)}")
    return lines
