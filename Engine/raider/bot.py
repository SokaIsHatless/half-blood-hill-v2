#!/usr/bin/env python3
"""Test opponent: cpp-style all-Standard economy that sends attack waves at the enemy.

Settings come from the file 'mode' next to this script:
  raider  (default) - from turn 60, every other Standard joins a hunting party
  rush              - from turn 25, every empty Standard hunts
Hunters go for the nearest enemy rover they know about, else march on the enemy vault and raid it.
"""
import os
import sys
from collections import deque

DIRS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
MODE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mode")).read().strip() \
    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mode")) else "raider"
START = {"rush": 25, "wave": 90}.get(MODE, 120)


def read_block():
    lines = []
    for raw in sys.stdin:
        line = raw.strip()
        if line == "END":
            return lines
        lines.append(line)
    sys.exit(0)


def dist(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


it = iter(read_block())
_, me, n, W, H, T = next(it).split()
me, W, H = int(me), int(W), int(H)
cfg = {}
for _ in range(int(next(it).split()[1])):
    k, v = next(it).split()
    cfg[k] = int(v)
vaults = {}
for _ in range(int(next(it).split()[1])):
    p, x, y = map(int, next(it).split())
    vaults[p] = (x, y)
home = vaults[me]
target_vault = [v for p, v in vaults.items() if p != me][0]
tile, ore = {}, {}
last_seen = {}  # enemy id -> (pos, turn)
print("READY", flush=True)

while True:
    it = iter(read_block())
    turn = int(next(it).split()[1])
    bank = 0
    for _ in range(int(next(it).split()[1])):
        q, b, *_r = map(int, next(it).split())
        if q == me:
            bank = b
    mine, enemies = [], []
    for _ in range(int(next(it).split()[1])):
        rid, owner, x, y, hp, cargo, cls, stuck = next(it).split()
        r = {"id": int(rid), "pos": (int(x), int(y)), "hp": int(hp), "cargo": int(cargo), "stuck": stuck == "1"}
        (mine if int(owner) == me else enemies).append(r)
    for _ in range(int(next(it).split()[1])):
        x, y, t, o, c = next(it).split()
        tile[(int(x), int(y))] = t
        ore[(int(x), int(y))] = int(o)
    for _ in range(int(next(it).split()[1])):
        next(it)
    for _ in range(int(next(it).split()[1])):
        next(it)
    for e in enemies:
        last_seen[e["id"]] = (e["pos"], turn)
    last_seen = {k: v for k, v in last_seen.items() if turn - v[1] <= 8}

    cmds = []
    if bank >= cfg["spawn_cost"] and len(mine) < cfg["max_rovers"] and not any(r["pos"] == home for r in mine):
        cmds.append("S")
    claimed = {r["pos"] for r in mine + enemies}

    def go(r, goal):
        if r["stuck"]:
            return
        seen = {r["pos"]: None}
        q = deque([r["pos"]])
        while q and len(seen) < 3000:
            cur = q.popleft()
            for d, (dx, dy) in DIRS.items():
                nx = (cur[0] + dx, cur[1] + dy)
                if nx in seen or not (0 <= nx[0] < W and 0 <= nx[1] < H) or tile.get(nx, ".") in "#H" \
                        or (nx in claimed and not goal(nx)):
                    continue
                seen[nx] = d if cur == r["pos"] else seen[cur]
                if goal(nx):
                    d0 = seen[nx]
                    dx0, dy0 = DIRS[d0]
                    claimed.discard(r["pos"])
                    claimed.add((r["pos"][0] + dx0, r["pos"][1] + dy0))
                    cmds.append(f"M {r['id']} {d0}")
                    return
                q.append(nx)

    for i, r in enumerate(sorted(mine, key=lambda r: r["id"])):
        adj = [e for e in enemies if dist(e["pos"], r["pos"]) <= 1]
        if adj:
            t = min(adj, key=lambda e: e["hp"])
            cmds.append(f"A {r['id']} {t['id']}")
            continue
        hunter = turn >= START and r["cargo"] == 0 and (MODE in ("rush", "wave") and r["id"] % 4 != 0 or r["id"] % 2 == 0) \
            and turn < int(T) - 20
        if hunter:
            known = [p for p, _t in last_seen.values()]
            if known:
                tgt = min(known, key=lambda p: dist(p, r["pos"]))
                go(r, lambda c: dist(c, tgt) <= 1)
            elif r["pos"] != target_vault:
                go(r, lambda c: c == target_vault)
            continue
        cap = cfg["base_cargo"]
        if r["cargo"] >= cap or (r["cargo"] > 0 and int(T) - turn < 30):
            go(r, lambda c: dist(c, home) <= 1 and c != home)
        elif ore.get(r["pos"], 0) > 0:
            cmds.append(f"X {r['id']}")
        else:
            go(r, lambda c: ore.get(c, 0) > 0 and c not in claimed)
    print(f"{turn};" + ";".join(cmds), flush=True)
