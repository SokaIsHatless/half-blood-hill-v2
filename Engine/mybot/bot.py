#!/usr/bin/env python3
"""Code Conquest bot -- v3: nearest-ore economy, miner/carrier crews, escorts and the vault trap.

How it plays
  * Spawns a rover every turn it can afford one (like the starters), choosing the class by need:
    Miners are the core (2x dig rate), Carriers are added only when miners work far enough from
    home that walking ore back would waste their time, Standards escort and fight, one Scout explores.
  * Every miner/standard picks its own ore tile, preferring tiles close to home (short hauls).
  * A carrier parks next to a miner, takes its ore just before the miner fills up, and hauls it home
    once nearly full. Miners close to home just walk their own ore back.
  * Non-fighters never end a turn next to an enemy and run when enemies come close; Standards
    attack anything adjacent (focus fire: finish what we can kill this turn) and go after
    enemies that threaten our workers.
  * The trap: when enemies push toward our vault (2+ within HOME_ZONE, or any next to it),
    workers run earlier, standards that are clearly outnumbered fall back to RALLY_MIN-MAX steps
    from the vault so attackers walk into turret range, then strike once they outnumber the
    attackers locally or the attackers are inside TRAP_RANGE. We spawn Standards until we have
    2 more than the invaders, and buy ARMOR/WEAPON level 1 if the push continues.
  * Idle rovers step aside for loaded rovers heading home (vault jams froze the bank in testing).
  * Endgame: stop spending when a new rover can't pay for itself, bring all cargo home in time.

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
        for _ in range(int(next(it).split()[1])):
            x, y, t, o, c = next(it).split()
            pos = (int(x), int(y))
            self.tile[pos] = t
            self.ore[pos] = int(o)
            self.coins[pos] = int(c)
        for _ in range(int(next(it).split()[1])):
            next(it)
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
        x, y = c
        return (0 <= x < self.W and 0 <= y < self.H and self.tile.get(c, ".") not in "#H"
                and c not in self.keepout and c != self.home)

    def home_distances(self):
        """Steps from every reachable tile to the nearest deposit tile (unknown tiles count as open)."""
        hd = {}
        q = deque()
        for d in self.deposit:
            if self.walkable(d):
                hd[d] = 0
                q.append(d)
        while q:
            cur = q.popleft()
            for dx, dy in DIRS.values():
                nxt = (cur[0] + dx, cur[1] + dy)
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
                nxt = (cur[0] + dx, cur[1] + dy)
                if nxt in seen or nxt in blocked or not self.walkable(nxt):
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
        wanted = set()   # tiles held by our own rovers that a homebound rover needs

        def go(r, goal, avoid=()):
            if r["stuck"]:
                return False
            pos = r["pos"]
            blocked = (claimed - {pos}) | set(avoid)
            d = self.bfs_step(pos, goal, blocked)
            if d is None and avoid:
                d = self.bfs_step(pos, goal, claimed - {pos})
            if d is None:
                return False
            dx, dy = DIRS[d]
            nxt = (pos[0] + dx, pos[1] + dy)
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
                nxt = (pos[0] + dx, pos[1] + dy)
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
            if cur and self.ore.get(cur, 0) > 0 and cur not in taken and cur not in danger:
                return cur
            best, best_s = None, INF
            for c, o in self.ore.items():
                if o <= 0 or c in taken or c in danger or c not in hd or self.tile.get(c) in ("~", "H"):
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
                return
            t = pick_target(r)
            if t is None:
                if r["cargo"] > 0:
                    step_home(r, danger)
                else:
                    explore(r)
                return
            if r["pos"] == t:
                cmds.append(f"X {r['id']}")
            else:
                go(r, lambda c: c == t, danger)

        # ---- standards: fight first, otherwise mine
        for r in by["STANDARD"]:
            if self.late():
                break
            if attack(r):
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
        for r in by["SCOUT"]:
            if self.late():
                break
            if any(dist(e["pos"], r["pos"]) <= FLEE_RADIUS for e in self.enemies) and flee(r):
                continue
            if r["cargo"] > 0 and going_home_time(r):
                step_home(r, danger)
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
                go(r, lambda c: dist(c, mpos) == 1, danger)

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
        if (self.turns_left() > SPAWN_STOP or (surge and self.turns_left() > 20)) \
                and not vault_busy and n < self.cfg.get("max_rovers", 40):
            want = "STANDARD" if surge else self.pick_spawn(by)
            if want and bank >= self.cost(want):
                cmds.append(f"S {want}")
                bank -= self.cost(want)
                self.spawned += 1
        if self.push and self.turns_left() > 30 and not cmds:
            # Under attack and nothing to spawn this turn: harden the team (ARMOR also heals).
            for name in ("ARMOR", "WEAPON"):
                if self.level(name) == 0 and bank >= self.upgrade_cost(1) + 50:
                    cmds.append(f"U {name}")
                    return
        if self.turns_left() > UPGRADE_STOP:
            up = self.pick_upgrade(by, bank, n)
            if up:
                cmds.append(f"U {up}")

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
        if threatened and standards < 2 + miners // 3:
            return "STANDARD"
        if standards < 1 + miners // 3:
            return "STANDARD"
        return "MINER"

    def pick_upgrade(self, by, bank, n):
        reserve = 0 if n >= self.cfg.get("max_rovers", 40) else 115
        plan = [("DRILL", len(by["MINER"]) >= 5),
                ("CARGO", len(by["CARRIER"]) >= 4),
                ("ARMOR", n >= 20),
                ("DRILL", len(by["MINER"]) >= 10),
                ("WEAPON", len(by["STANDARD"]) >= 6),
                ("CARGO", len(by["CARRIER"]) >= 8),
                ("ARMOR", n >= 30)]
        for name, ok in plan:
            lv = self.level(name)
            if ok and lv < self.cfg.get("max_level", 3) and bank >= self.upgrade_cost(lv + 1) + reserve:
                return name
        return None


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
