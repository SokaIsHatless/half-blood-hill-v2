#!/usr/bin/env python3
"""Code Conquest bot -- v4.

How it plays
  * Spawns a rover every turn it can afford one, choosing the class by need: Miners are the core,
    Carriers only when miners work far from home, Standards escort/fight, one Scout explores and
    tests portals.
  * Upgrades by team size (UPGRADE_PLAN): DRILL at 8 rovers, CARGO at 10, level 2 at 14-18,
    ARMOR/WEAPON from 22. While one is due we save for it instead of spawning.
  * Firepower matching: if the enemy's WEAPON/ARMOR is above ours, those come first; if we've seen
    3+ enemy Standards recently (ARMY_MEMORY), we build Standards to match their army.
  * Hunting: when our Standards clearly out-gun their whole army, they go after enemy workers.
  * The trap: enemies pushing toward our vault meet standards that wait near the turret until they
    outnumber the attackers locally, plus a Standard surge and ARMOR/WEAPON.
  * Movement: only nearby rovers count as obstacles (far ones will have moved); a target a rover
    fails to reach twice is avoided by everyone for 20 turns; carriers park off ore; idle rovers
    step aside for loaded ones heading home.
  * Map memory: known mines stay remembered after the sensing rover leaves; portals we've used are
    shortcuts in every route (including the way home); untested portals are avoided.
  * Endgame: stop spending near the end and bring all cargo home in time.
  * Diagnostics: every 100 turns stderr shows why idle rovers were idle ("idle reasons").

Tested and NOT kept (each lost in benchmarks): upgrading on a fixed clock, earlier upgrades,
workers fleeing earlier, standards guarding miners as a group, routing around oil, mirroring
terrain, early sweeping scout, SENSOR in the plan, and big-map tweaks (more/fewer carriers, two
scouts, mining closer to home).

RULE #1: stdout is for commands only. Debug output goes to stderr via log().
"""
import sys
import time
from collections import deque

DIRS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
UPGRADES = ["CARGO", "DRILL", "ARMOR", "WEAPON", "SENSOR"]
INF = 10 ** 9
import os
# Per-rover trace: put e.g. "60-64" in a file named debug_turns next to bot.py (delete it before submitting).
DEBUG = tuple(map(int, open("debug_turns").read().split("-"))) if os.path.exists("debug_turns") else None

# ---------------------------------------------------------------- tunables
SELF_HAUL_DIST = 5         # miners this close to home (in steps) carry their own ore
CARRIER_FULL = 0.8         # carriers head home once this full
SPAWN_STOP = 50            # no new rovers in the last N turns (they can't pay for themselves)
UPGRADE_STOP = 60          # no upgrades in the last N turns
HOME_MARGIN = 4            # endgame slack on top of the walk home
FLEE_RADIUS = 2            # non-fighters run from enemies this close
THREAT_RADIUS = 6          # standards respond to enemies this close to our workers
TIME_BUDGET = 0.55         # fraction of turn_ms we allow ourselves
# The trap: when enemies push into our side, pull workers back toward the vault turret, hold the
# standards near home until they outnumber the attackers locally, then strike with focus fire.
HOME_ZONE = 8              # enemies this close to our vault count as invaders
TRAP_RANGE = 4             # inside this distance of our vault the turret is helping us fight
RALLY_MIN, RALLY_MAX = 3, 4  # where outnumbered standards wait (steps from the deposit tiles)
# Upgrades: once we have N rovers we want that upgrade at the next level, and we save for it
# instead of spawning. Upgrades are team-wide, so they pay off once enough rovers share them
# (tying them to the clock instead starved our growth). The replays showed strong teams at
# level 2-3 by turn ~100, while we bought our first upgrade around turn 137.
UPGRADE_PLAN = [(8, "DRILL"), (10, "CARGO"), (14, "DRILL"), (18, "CARGO"),
                (22, "ARMOR"), (24, "WEAPON"), (26, "DRILL"), (30, "CARGO"),
                (34, "ARMOR"), (36, "WEAPON")]
MATCH_FROM = 10              # match the enemy's WEAPON/ARMOR once we have this many rovers


def log(*a):
    print(*a, file=sys.stderr, flush=True)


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


class Bot:
    def __init__(self):
        it = iter(read_block())
        _, me, n_players, w, h, max_turns = next(it).split()
        self.me, self.P, self.W, self.H = int(me), int(n_players), int(w), int(h)
        self.max_turns = int(max_turns)
        self.cfg = {}
        for _ in range(int(next(it).split()[1])):
            k, v = next(it).split()
            self.cfg[k] = int(v)
        self.vaults = {}
        for _ in range(int(next(it).split()[1])):
            p, x, y = map(int, next(it).split())
            self.vaults[p] = (x, y)
        self.home = self.vaults[self.me]
        self.enemy_vaults = [v for p, v in self.vaults.items() if p != self.me]
        self.deposit = [(self.home[0] + dx, self.home[1] + dy) for dx, dy in DIRS.values()
                        if 0 <= self.home[0] + dx < self.W and 0 <= self.home[1] + dy < self.H]

        self.tile, self.ore, self.coins = {}, {}, {}
        self.target = {}          # rover id -> ore tile it is working
        self.carrier_state = {}   # carrier id -> "load" | "haul"
        self.serving = {}         # carrier id -> miner id
        self.threat_turn = -99    # last turn an enemy came near our workers
        self.spawned = 0
        from collections import Counter
        self.idle_why = Counter()
        self.fails = {}           # rover id -> consecutive turns it could not reach its target
        self.enemy_seen = {}
        self.portal_link = {}     # portal tile -> where it leads (known once one of ours used it)
        self.bad_until = {}       # tile -> turn until which nobody targets it (shared lesson)
        tr = self.cfg.get("turret_range", 2)
        self.keepout = {(vx + dx, vy + dy) for vx, vy in self.enemy_vaults
                        for dx in range(-tr, tr + 1) for dy in range(-tr, tr + 1) if abs(dx) + abs(dy) <= tr}

    # ------------------------------------------------------------------ parsing
    def read_turn(self):
        it = iter(read_block())
        self.t0 = time.time()
        self.turn = int(next(it).split()[1])
        self.players = {}
        for _ in range(int(next(it).split()[1])):
            q, bank, alive, *lv = map(int, next(it).split())
            self.players[q] = {"bank": bank, "alive": alive, "levels": dict(zip(UPGRADES, lv))}
        self.my_rovers, self.enemies = [], []
        for _ in range(int(next(it).split()[1])):
            rid, owner, x, y, hp, cargo, cls, stuck = next(it).split()
            r = {"id": int(rid), "owner": int(owner), "pos": (int(x), int(y)), "hp": int(hp),
                 "cargo": int(cargo), "cls": cls, "stuck": stuck == "1"}
            (self.my_rovers if r["owner"] == self.me else self.enemies).append(r)
        occupied = {r["pos"] for r in self.my_rovers + self.enemies}
        for _ in range(int(next(it).split()[1])):
            x, y, t, o, c = next(it).split()
            pos = (int(x), int(y))
            # Mines are only reported while sensed: keep remembering them (unless someone is
            # standing there, which means it went off).
            if t == "." and self.tile.get(pos) == "H" and pos not in occupied:
                t = "H"
            self.tile[pos] = t
            self.ore[pos] = int(o)
            self.coins[pos] = int(c)
        for _ in range(int(next(it).split()[1])):
            ax, ay, bx, by_ = map(int, next(it).split())
            self.portal_link[(ax, ay)] = (bx, by_)
            self.portal_link[(bx, by_)] = (ax, ay)
        for _ in range(int(next(it).split()[1])):
            log(f"[turn {self.turn}] engine warning: {next(it)}")
        self.coins = {p: c for p, c in self.coins.items() if c > 0}

    # ------------------------------------------------------------------ stats
    def level(self, name):
        return self.players[self.me]["levels"].get(name, 0)

    def pct(self, cls, key):
        return 100 if cls == "STANDARD" else self.cfg.get(f"{cls.lower()}_{key}", 100)

    def cost(self, cls):
        return self.cfg["spawn_cost"] if cls == "STANDARD" else self.cfg[f"{cls.lower()}_cost"]

    def cap_of(self, cls):
        base = self.cfg.get("base_cargo", 60) + self.cfg.get("up_cargo", 30) * self.level("CARGO")
        return base * self.pct(cls, "cargo") // 100

    def rate_of(self, cls):
        base = self.cfg.get("base_mine", 10) + self.cfg.get("up_mine", 5) * self.level("DRILL")
        return base * self.pct(cls, "mine") // 100

    def attack_of(self, cls):
        base = self.cfg.get("base_attack", 20) + self.cfg.get("up_attack", 10) * self.level("WEAPON")
        return base * self.pct(cls, "attack") // 100

    def upgrade_cost(self, lv):
        return self.cfg.get(f"up_cost_{lv}", {1: 150, 2: 300, 3: 600}.get(lv, INF))

    def turns_left(self):
        return self.max_turns - self.turn

    def late(self):
        return time.time() - self.t0 > self.cfg.get("turn_ms", 250) / 1000.0 * TIME_BUDGET

    # ------------------------------------------------------------------ maps
    def walkable(self, c):
        """Tiles we may stand on. Portals aren't: stepping onto one warps you (see land())."""
        x, y = c
        return (0 <= x < self.W and 0 <= y < self.H and self.tile.get(c, ".") not in "#HP"
                and c not in self.keepout and c != self.home)

    def land(self, c):
        """Where a step onto tile c actually leaves us, or None if we shouldn't step there.
        Known portals are shortcuts; portals we haven't tried yet are avoided (we used to warp
        by accident)."""
        if self.tile.get(c) == "P":
            exit_ = self.portal_link.get(c)
            return exit_ if exit_ and self.walkable(exit_) else None
        return c if self.walkable(c) else None

    def home_distances(self):
        """Steps from every reachable tile to the nearest deposit tile (unknown tiles count as open).
        Built backwards from the vault; a known portal lets the tiles next to its entrance reach
        whatever is next to its exit in one step."""
        hd = {}
        q = deque()
        for d in self.deposit:
            if self.walkable(d):
                hd[d] = 0
                q.append(d)
        entrances_to = {}  # exit tile -> portal entrance tiles that lead there
        for a, b in self.portal_link.items():
            entrances_to.setdefault(b, []).append(a)
        while q:
            cur = q.popleft()
            prevs = [(cur[0] + dx, cur[1] + dy) for dx, dy in DIRS.values()]
            for a in entrances_to.get(cur, ()):   # stepping onto entrance a lands on cur
                prevs += [(a[0] + dx, a[1] + dy) for dx, dy in DIRS.values()]
            for nxt in prevs:
                if nxt not in hd and self.walkable(nxt):
                    hd[nxt] = hd[cur] + 1
                    q.append(nxt)
        return hd

    def bfs_step(self, start, is_goal, blocked, cap=5000):
        if is_goal(start):
            return None
        seen = {start: None}
        q = deque([start])
        while q and len(seen) < cap:
            cur = q.popleft()
            for d, (dx, dy) in DIRS.items():
                step = (cur[0] + dx, cur[1] + dy)
                nxt = self.land(step)   # known portals are shortcuts, untested ones avoided
                if nxt is None or nxt in seen or nxt in blocked or step in blocked:
                    continue
                seen[nxt] = d if cur == start else seen[cur]
                if is_goal(nxt):
                    return seen[nxt]
                q.append(nxt)
        return None

    # ------------------------------------------------------------------ main
    def decide(self):
        cmds = []
        me = self.players[self.me]
        bank = me["bank"]
        hd = self.home_distances()
        self.hd = hd
        alive = {r["id"] for r in self.my_rovers}
        self.target = {k: v for k, v in self.target.items() if k in alive}
        self.serving = {k: v for k, v in self.serving.items() if k in alive and v in alive}
        by = {"STANDARD": [], "MINER": [], "CARRIER": [], "SCOUT": []}
        for r in self.my_rovers:
            by[r["cls"]].append(r)
        rover_of = {r["id"]: r for r in self.my_rovers}

        for e in self.enemies:
            self.enemy_seen[e["id"]] = (self.turn, e["cls"], e["pos"], e["hp"])
        self.enemy_seen = {k: v for k, v in self.enemy_seen.items() if self.turn - v[0] <= 40}

        # Enemy danger zone: tiles an enemy could hit next turn (adjacent to it now or after one step).
        fighters = [e for e in self.enemies]
        danger = set()
        for e in fighters:
            ex, ey = e["pos"]
            for dx in range(-2, 3):
                for dy in range(-2, 3):
                    if abs(dx) + abs(dy) <= 2:
                        danger.add((ex + dx, ey + dy))
        workers = by["MINER"] + by["CARRIER"] + by["SCOUT"]
        if any(dist(e["pos"], w["pos"]) <= THREAT_RADIUS for e in self.enemies for w in workers + by["STANDARD"]):
            self.threat_turn = self.turn

        # ---- trap: who is invading?
        # Only enemies coming at our vault count: enemies merely mining near our miners are
        # handled by normal escorting (treating them as a push made us too passive).
        self.invaders = [e for e in self.enemies if dist(e["pos"], self.home) <= HOME_ZONE]
        self.push = len(self.invaders) >= 2 or any(dist(e["pos"], self.home) <= 2 for e in self.invaders)
        if self.push:
            self.threat_turn = self.turn

        # ---- team commands
        self.spawn_and_upgrade(cmds, by, bank)

        claimed = {r["pos"] for r in self.my_rovers + self.enemies}
        final = {r["id"]: r["pos"] for r in self.my_rovers}
        incoming = {}
        own_at = {r["pos"] for r in self.my_rovers}
        enemy_at = {e["pos"] for e in self.enemies}
        wanted = set()   # tiles held by our own rovers that a homebound rover needs

        why = {}  # rover id -> reason it did nothing this turn (diagnostics)

        def go(r, goal, avoid=()):
            if r["stuck"]:
                why[r["id"]] = "stuck_oil"
                return False
            pos = r["pos"]
            # Only nearby rovers are real obstacles: ours further away will have moved on by the
            # time we get there (treating every rover as a wall left 7-10% of our rovers with
            # "no path" every turn). Enemies always count.
            near_claims = {c for c in claimed if dist(c, pos) <= 2} | enemy_at
            blocked = (near_claims - {pos}) | set(avoid)
            d = self.bfs_step(pos, goal, blocked)
            if d is None and avoid:
                d = self.bfs_step(pos, goal, near_claims - {pos})
            if d is None:
                why[r["id"]] = "no_path"
                return False
            dx, dy = DIRS[d]
            nxt = self.land((pos[0] + dx, pos[1] + dy)) or (pos[0] + dx, pos[1] + dy)
            claimed.discard(pos)
            claimed.add(nxt)
            final[r["id"]] = nxt
            cmds.append(f"M {r['id']} {d}")
            return True

        def step_home(r, avoid=()):
            """Walk down the home-distance map (cheap: no search). Falls back to BFS."""
            if r["stuck"]:
                return False
            pos = r["pos"]
            here = hd.get(pos, INF)
            best = None
            for d, (dx, dy) in DIRS.items():
                nxt = self.land((pos[0] + dx, pos[1] + dy))
                if nxt is None:
                    continue
                if hd.get(nxt, INF) < here and nxt in own_at:
                    wanted.add(nxt)  # one of ours is in the way: ask it to yield (see end of turn)
                if nxt in claimed or nxt in avoid or hd.get(nxt, INF) >= here:
                    continue
                if best is None or hd[nxt] < hd[best[1]]:
                    best = (d, nxt)
            if best is None:
                # hd is an exact distance map, so no better neighbour means the way is blocked by
                # a rover: wait in line instead of detouring (detours made rovers bounce forever).
                if pos not in hd:
                    return go(r, lambda c: c in self.deposit, avoid)
                why[r["id"]] = "queue_home"
                return False
            d, nxt = best
            claimed.discard(pos)
            claimed.add(nxt)
            final[r["id"]] = nxt
            cmds.append(f"M {r['id']} {d}")
            return True

        def flee(r):
            """Move to the free neighbour farthest from enemies, ties broken toward home."""
            if r["stuck"]:
                return False
            pos = r["pos"]
            options = []
            for d, (dx, dy) in DIRS.items():
                nxt = (pos[0] + dx, pos[1] + dy)
                if nxt in claimed or not self.walkable(nxt):
                    continue
                gap = min(dist(nxt, e["pos"]) for e in self.enemies)
                options.append((gap, -hd.get(nxt, INF), d, nxt))
            if not options:
                return False
            here_gap = min(dist(pos, e["pos"]) for e in self.enemies)
            gap, _, d, nxt = max(options)
            if gap < here_gap:
                return False
            claimed.discard(pos)
            claimed.add(nxt)
            final[r["id"]] = nxt
            cmds.append(f"M {r['id']} {d}")
            return True

        planned = {}  # enemy id -> damage already committed this turn

        def attack(r):
            """Focus fire: finish an enemy our attacks can kill this turn, else hit the weakest."""
            rng = self.cfg.get("attack_range", 1)
            near = [e for e in self.enemies if dist(e["pos"], r["pos"]) <= rng]
            if not near:
                return False
            dmg = self.attack_of(r["cls"])
            left = lambda e: e["hp"] - planned.get(e["id"], 0)
            alive_near = [e for e in near if left(e) > 0] or near
            killable = [e for e in alive_near if left(e) <= dmg]
            t = min(killable or alive_near, key=lambda e: (left(e), -e["cargo"]))
            planned[t["id"]] = planned.get(t["id"], 0) + dmg
            cmds.append(f"A {r['id']} {t['id']}")
            return True

        def going_home_time(r):
            return self.turns_left() <= hd.get(r["pos"], 0) + HOME_MARGIN + hd.get(r["pos"], 0) // 4

        def pick_target(r):
            """Unclaimed ore tile, close to home, close to the rover, away from enemies."""
            cur = self.target.get(r["id"])
            taken = {t for k, t in self.target.items() if k != r["id"]}
            occupied = (own_at | enemy_at) - {r["pos"]}
            bad = {c for c, until in self.bad_until.items() if until > self.turn}
            if cur and self.ore.get(cur, 0) > 0 and cur not in taken and cur not in danger \
                    and cur not in occupied and cur not in bad:
                return cur
            best, best_s = None, INF
            for c, o in self.ore.items():
                if o <= 0 or c in taken or c in danger or c not in hd or self.tile.get(c) in ("~", "H") \
                        or c in occupied or c in bad:
                    continue
                s = 2 * hd[c] + dist(c, r["pos"]) - min(o, 200) / 50
                if s < best_s:
                    best, best_s = c, s
            if best is None:
                self.target.pop(r["id"], None)
            else:
                self.target[r["id"]] = best
            return best

        def explore(r):
            # Nearest unknown ground, preferring our half of the map.
            return go(r, lambda c: c not in self.tile and dist(c, self.home) < dist(c, self.enemy_vaults[0])
                      if self.enemy_vaults else c not in self.tile, danger)

        def work(r):
            """Mine-and-haul loop shared by miners and standards."""
            cap = self.cap_of(r["cls"])
            if r["cargo"] >= cap or (r["cargo"] > 0 and going_home_time(r)):
                step_home(r, danger)
                return
            if going_home_time(r):
                why[r["id"]] = "endgame_wait"
                return
            t = pick_target(r)
            if t is None:
                if r["cargo"] > 0:
                    step_home(r, danger)
                else:
                    why[r["id"]] = "no_target"
                    explore(r)
                return
            if r["pos"] == t:
                self.fails[r["id"]] = 0
                cmds.append(f"X {r['id']}")
            elif go(r, lambda c: c == t, danger):
                self.fails[r["id"]] = 0
            elif not r["stuck"]:
                # Couldn't get there. Twice in a row -> everyone avoids that tile for a while
                # (dead-end pockets with a rover in the entrance trapped miners for many turns).
                self.fails[r["id"]] = self.fails.get(r["id"], 0) + 1
                if self.fails[r["id"]] >= 2:
                    self.bad_until[t] = self.turn + 20
                    self.target.pop(r["id"], None)
                    self.fails[r["id"]] = 0

        # ---- standards: fight first, otherwise mine
        for r in by["STANDARD"]:
            if self.late():
                break
            if attack(r):
                continue
            # Hunt their workers when our army is clearly stronger and nobody is near our vault.
            army = by["STANDARD"]
            our_army = self.strength(army, True)
            ea = self.enemy_army()
            their_army = sum(v[3] for v in ea) * (20 + 10 * self.enemy_level("WEAPON")) * len(ea)
            if self.turn >= 60 and len(army) >= 3 and our_army >= 1.5 * max(1, their_army) \
                    and not any(dist(e["pos"], self.home) <= HOME_ZONE for e in self.enemies):
                prey = [e for e in self.enemies if e["cls"] != "STANDARD" and e["pos"] not in self.keepout]
                if prey and r["cargo"] < self.cap_of("STANDARD"):
                    tgt = min(prey, key=lambda e: dist(e["pos"], r["pos"]))
                    if dist(tgt["pos"], r["pos"]) <= 12 and go(r, lambda c: dist(c, tgt["pos"]) == 1):
                        continue
            threats = [e for e in self.enemies
                       if (any(dist(e["pos"], w["pos"]) <= THREAT_RADIUS for w in workers)
                           or e in self.invaders) and e["pos"] not in self.keepout]
            if threats and (r["cargo"] < self.cap_of("STANDARD") or self.push):
                # Raiders on/next to our vault first (they steal and block spawns), then the nearest.
                tgt = min(threats, key=lambda e: (dist(e["pos"], self.home) > 1, dist(e["pos"], r["pos"])))
                allies = sum(1 for o in by["STANDARD"] if dist(o["pos"], tgt["pos"]) <= 3) \
                    + (dist(r["pos"], tgt["pos"]) > 3)
                foes = sum(1 for e in self.enemies if dist(e["pos"], tgt["pos"]) <= 3)
                in_trap = dist(tgt["pos"], self.home) <= TRAP_RANGE
                if not self.push or allies >= foes or in_trap:
                    # Strike: normal escort duty, or during a push only when we outnumber them
                    # here or the turret is fighting with us.
                    if dist(tgt["pos"], r["pos"]) <= THREAT_RADIUS + 6 and go(r, lambda c: dist(c, tgt["pos"]) == 1):
                        continue
                elif self.push and foes > allies + 1:
                    # Clearly outnumbered out in the open: fall back toward the turret and let them come.
                    if not (RALLY_MIN <= hd.get(r["pos"], INF) <= RALLY_MAX):
                        if go(r, lambda c: RALLY_MIN <= hd.get(c, INF) <= RALLY_MAX and c not in wanted):
                            continue
                    else:
                        continue
            work(r)

        # ---- scouts: explore early, keep watch later
        untested = [c for c, t in self.tile.items() if t == "P" and c not in self.portal_link
                    and all(dist(c, ev) > 6 for ev in self.enemy_vaults)]
        for r in by["SCOUT"]:
            if self.late():
                break
            if any(dist(e["pos"], r["pos"]) <= FLEE_RADIUS for e in self.enemies) and flee(r):
                continue
            if r["cargo"] > 0 and going_home_time(r):
                step_home(r, danger)
                continue
            # Try each portal once, so every rover can use it as a shortcut afterwards.
            if untested and self.turn < 200:
                tgt = min(untested, key=lambda c: dist(c, r["pos"]))
                if dist(tgt, r["pos"]) == 1 and tgt not in claimed:
                    d = next(k for k, (dx, dy) in DIRS.items() if (r["pos"][0] + dx, r["pos"][1] + dy) == tgt)
                    cmds.append(f"M {r['id']} {d}")
                    continue
                if go(r, lambda c: dist(c, tgt) == 1, danger):
                    continue
            if not explore(r):
                work(r)

        # ---- carriers (before miners so miners know where carriers end up)
        loaded_by = {}
        for r in by["CARRIER"]:
            if self.late():
                break
            cap = self.cap_of("CARRIER")
            state = self.carrier_state.get(r["id"], "load")
            if r["cargo"] >= cap * CARRIER_FULL or (r["cargo"] > 0 and going_home_time(r)):
                state = "haul"
            elif r["cargo"] == 0:
                state = "load"
            self.carrier_state[r["id"]] = state
            if any(dist(e["pos"], r["pos"]) <= FLEE_RADIUS for e in self.enemies):
                if r["cargo"] > 0:
                    self.carrier_state[r["id"]] = state = "haul"
                if state == "haul" and step_home(r, danger):
                    continue
                if flee(r):
                    continue
            if state == "haul":
                self.serving.pop(r["id"], None)
                step_home(r, danger)
                continue
            if going_home_time(r):
                continue
            # Serve the far-out miner with the most ore that no other carrier is serving.
            served = {m for c, m in self.serving.items() if c != r["id"]}
            far = [m for m in by["MINER"] if hd.get(m["pos"], 0) > SELF_HAUL_DIST and m["id"] not in served]
            if not far:
                # Nobody far out: help any loaded miner rather than loiter.
                far = [m for m in by["MINER"] if m["cargo"] > 0 and m["id"] not in served
                       and hd.get(m["pos"], 0) > 2]
            mid = self.serving.get(r["id"])
            if mid not in {m["id"] for m in far}:
                if far:
                    m = max(far, key=lambda m: m["cargo"] - 2 * dist(m["pos"], r["pos"]))
                    mid = m["id"]
                    self.serving[r["id"]] = mid
                else:
                    mid = None
                    self.serving.pop(r["id"], None)
            if mid is None:
                why[r["id"]] = "carrier_no_miner"
                if r["cargo"] > 0:
                    self.carrier_state[r["id"]] = "haul"
                    step_home(r, danger)
                elif by["MINER"]:
                    # Nothing to collect: wait out by the miners, away from the vault lanes.
                    out = [m["pos"] for m in by["MINER"] if hd.get(m["pos"], 0) > 3]
                    if out and min(dist(r["pos"], m) for m in out) > 2:
                        go(r, lambda c: hd.get(c, 0) > 3 and any(dist(c, m) <= 2 for m in out), danger)
                continue
            mpos = rover_of[mid]["pos"]
            if dist(r["pos"], mpos) > 1:
                # Park next to the miner on a tile without ore, so we don't block other miners.
                if not go(r, lambda c: dist(c, mpos) == 1 and self.ore.get(c, 0) == 0, danger):
                    go(r, lambda c: dist(c, mpos) == 1, danger)
            else:
                why[r["id"]] = "carrier_waiting_by_miner"

        # ---- miners
        for r in by["MINER"]:
            if self.late():
                if self.ore.get(r["pos"], 0) > 0 and r["cargo"] < self.cap_of("MINER"):
                    cmds.append(f"X {r['id']}")
                continue
            near = [e for e in self.enemies if dist(e["pos"], r["pos"]) <= FLEE_RADIUS + (1 if self.push else 0)]
            if near:
                if flee(r) or attack(r):
                    continue
                why[r["id"]] = "cornered"
            cap, rate = self.cap_of("MINER"), self.rate_of("MINER")
            # Hand over to a carrier next to us (after moves) before we would overflow.
            if r["cargo"] > 0 and (r["cargo"] + rate > cap or going_home_time(r) or self.ore.get(r["pos"], 0) == 0):
                for c in by["CARRIER"]:
                    room = self.cap_of("CARRIER") - c["cargo"] - incoming.get(c["id"], 0)
                    if self.carrier_state.get(c["id"]) == "load" and room > 0 \
                            and dist(final[c["id"]], final[r["id"]]) <= self.cfg.get("transfer_range", 1):
                        cmds.append(f"T {r['id']} {c['id']}")
                        incoming[c["id"]] = incoming.get(c["id"], 0) + min(room, r["cargo"])
                        break
                else:
                    c = None
                if cmds and cmds[-1].startswith(f"T {r['id']} "):
                    continue
            if r["cargo"] >= cap and hd.get(r["pos"], 0) > SELF_HAUL_DIST:
                # Full and far out: wait if our carrier is close, else walk it home.
                mine_carrier = [c for c, m in self.serving.items() if m == r["id"]]
                if any(dist(rover_of[c]["pos"], r["pos"]) <= 3 for c in mine_carrier if c in rover_of):
                    why[r["id"]] = "full_wait_carrier"
                    continue
            work(r)

        # ---- keep the vault entrance clear: nobody idles on a deposit tile or the vault itself
        busy = {int(c.split()[1]) for c in cmds if c[0] in "MXTAR"}
        for r in self.my_rovers:
            if r["id"] in busy or r["stuck"] or r["cargo"] > 0:
                continue
            if r["pos"] in wanted or hd.get(r["pos"], INF) <= 2 or r["pos"] == self.home:
                # Idle rovers in the way of rovers coming home froze the bank for 100+ turns in
                # testing (twice). Step aside: any free neighbour that nobody is queueing for,
                # preferring one farther from the vault.
                pos = r["pos"]
                opts = []
                for d, (dx, dy) in DIRS.items():
                    nxt = (pos[0] + dx, pos[1] + dy)
                    if nxt in claimed or nxt in wanted or not self.walkable(nxt) or nxt in self.deposit:
                        continue
                    opts.append((hd.get(nxt, 0), d, nxt))
                if opts:
                    _, d, nxt = max(opts)
                    claimed.discard(pos); claimed.add(nxt); final[r["id"]] = nxt
                    cmds.append(f"M {r['id']} {d}")

        acted = {int(c.split()[1]) for c in cmds if c[0] in "MXTAR"}
        for r in self.my_rovers:
            if r["id"] not in acted:
                self.idle_why[(r["cls"][:3], why.get(r["id"], "other"))] += 1
            else:
                self.idle_why[(r["cls"][:3], "ACTED")] += 1
        if self.turn == self.max_turns or self.turn % 100 == 0:
            tot = {}
            for (c, w), v in self.idle_why.items():
                tot[c] = tot.get(c, 0) + v
            log(f"[turn {self.turn}] idle reasons: " + ", ".join(
                f"{c}:{w} {100 * v / tot[c]:.0f}%" for (c, w), v in sorted(self.idle_why.items(), key=lambda x: -x[1])
                if w != "ACTED" and v / tot[c] >= 0.02))

        if DEBUG and DEBUG[0] <= self.turn <= DEBUG[1]:
            acts = {int(c.split()[1]): c for c in cmds if c[0] in "MXTAR"}
            for r in self.my_rovers:
                log(f"  t{self.turn} {r['id']:>3} {r['cls'][:3]} {r['pos']} hd={hd.get(r['pos'])} cargo={r['cargo']} "
                    f"tgt={self.target.get(r['id'])} st={self.carrier_state.get(r['id'])} -> {acts.get(r['id'])}")
            log(f"  t{self.turn} team: {[c for c in cmds if c[0] in 'SU']}")
        if self.turn % 25 == 0:
            log(f"[turn {self.turn}] bank {bank} n={len(self.my_rovers)} "
                f"{ {k: len(v) for k, v in by.items()} } far_miners "
                f"{sum(1 for m in by['MINER'] if hd.get(m['pos'], 0) > SELF_HAUL_DIST)} "
                f"lv {me['levels']} enemies_seen {len(self.enemies)}")
        return cmds

    # ------------------------------------------------------------------ spending
    def spawn_and_upgrade(self, cmds, by, bank):
        n = len(self.my_rovers)
        vault_busy = any(r["pos"] == self.home for r in self.my_rovers + self.enemies)
        surge = self.push and len(by["STANDARD"]) < len(self.invaders) + 2
        maxlv = self.cfg.get("max_level", 3)

        # 1. Upgrade first when one is due (or the enemy out-guns us); save for it if needed.
        due = self.next_upgrade() if self.turns_left() > UPGRADE_STOP else None
        saving = False
        if due:
            cost = self.upgrade_cost(self.level(due) + 1)
            if bank >= cost:
                cmds.append(f"U {due}")
                bank -= cost
            elif not surge:
                saving = True

        # 2. Spawn with whatever is left (a defensive surge ignores saving).
        if not saving and (self.turns_left() > SPAWN_STOP or (surge and self.turns_left() > 20)) \
                and not vault_busy and n < self.cfg.get("max_rovers", 40):
            want = "STANDARD" if surge else self.pick_spawn(by)
            if want and bank >= self.cost(want):
                cmds.append(f"S {want}")
                bank -= self.cost(want)
                self.spawned += 1

        # 3. At the rover cap (or with spare money), keep buying the rest of the upgrades.
        if not due and self.turns_left() > UPGRADE_STOP and not any(c.startswith("U ") for c in cmds):
            spare = 0 if n >= self.cfg.get("max_rovers", 40) else 150
            for name in ("DRILL", "CARGO", "ARMOR", "WEAPON"):
                lv = self.level(name)
                if lv < maxlv and bank >= self.upgrade_cost(lv + 1) + spare:
                    cmds.append(f"U {name}")
                    break

    def unit_power(self, r, mine):
        """(hp, attack) of a rover with its team's upgrade levels."""
        if mine:
            return r["hp"], self.attack_of(r["cls"])
        lv = self.enemy_level("WEAPON")
        base = self.cfg.get("base_attack", 20) + self.cfg.get("up_attack", 10) * lv
        return r["hp"], base * self.pct(r["cls"], "attack") // 100

    def strength(self, rovers, mine):
        hp = sum(self.unit_power(r, mine)[0] for r in rovers)
        atk = sum(self.unit_power(r, mine)[1] for r in rovers)
        return hp * atk

    def local_fight(self, spot, extra_mine=()):
        """(our strength, their strength) around a spot, counting the vault turret on our side."""
        ours = [r for r in self.my_rovers if dist(r["pos"], spot) <= 4 and r["cls"] != "SCOUT"]
        ours += [r for r in extra_mine if r not in ours]
        theirs = [e for e in self.enemies if dist(e["pos"], spot) <= 4]
        us = self.strength(ours, True)
        if dist(spot, self.home) <= self.cfg.get("turret_range", 2) + 2:
            us += 300 * max(1, len(theirs)) * self.cfg.get("turret_damage", 10)  # turret: free damage
        return us, self.strength(theirs, False)

    def enemy_army(self):
        """Enemy Standards seen in the last 40 turns (they may be out of sight now)."""
        return [v for v in self.enemy_seen.values()
                if v[1] == "STANDARD" and self.turn - v[0] <= 40]

    def enemy_level(self, name):
        return max((p["levels"].get(name, 0) for q, p in self.players.items() if q != self.me), default=0)

    def next_upgrade(self):
        """The upgrade we should be buying now, or None.
        Combat levels the enemy has and we don't come first: their upgraded Standards (220 HP,
        50 attack at level 3) wiped out our level-0 rovers in the replays."""
        maxlv = self.cfg.get("max_level", 3)
        n = len(self.my_rovers)
        if n >= MATCH_FROM:
            behind = [(self.enemy_level(k) - self.level(k), k) for k in ("ARMOR", "WEAPON")
                      if self.enemy_level(k) > self.level(k) and self.level(k) < maxlv]
            if behind:
                return max(behind)[1]
        wanted = {}
        for need, name in UPGRADE_PLAN:
            if n >= need:
                wanted[name] = wanted.get(name, 0) + 1
        for need, name in UPGRADE_PLAN:   # first one in plan order that we're short of
            if n >= need and self.level(name) < min(wanted[name], maxlv):
                return name
        return None


    def pick_spawn(self, by):
        miners, carriers = len(by["MINER"]), len(by["CARRIER"])
        standards, scouts = len(by["STANDARD"]), len(by["SCOUT"])
        hd = self.hd
        # Carriers needed: ore a far miner digs during one round trip, divided by carrier cargo.
        need = 0.0
        for m in by["MINER"]:
            d = hd.get(m["pos"], 0)
            if d > SELF_HAUL_DIST:
                need += self.rate_of("MINER") * (2 * d + 4) / self.cap_of("CARRIER")
        need = min(need, 1.0 * miners)
        threatened = self.turn - self.threat_turn <= 15
        if scouts == 0 and self.turn >= 40 and self.turn < 120:
            return "SCOUT"
        if carriers < int(need) and miners >= 3 and self.turns_left() > 70:
            return "CARRIER"
        enemy_std = len(self.enemy_army())
        if enemy_std >= 3 and standards < min(enemy_std + 2, 2 + miners):
            return "STANDARD"
        if threatened and standards < 2 + miners // 3:
            return "STANDARD"
        if standards < 1 + miners // 3:
            return "STANDARD"
        return "MINER"


def main():
    bot = Bot()
    print("READY", flush=True)
    log(f"I am player {bot.me} of {bot.P}, vault at {bot.home}, map {bot.W}x{bot.H}")
    while True:
        bot.read_turn()
        try:
            cmds = bot.decide()
        except Exception as e:  # never crash: an empty turn is better than elimination
            import traceback
            log(f"[turn {bot.turn}] error: {e!r}\n{traceback.format_exc()}")
            cmds = []
        print(f"{bot.turn};" + ";".join(cmds), flush=True)


if __name__ == "__main__":
    main()
