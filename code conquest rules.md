#!/usr/bin/env python3
"""Code Conquest bot -- phase 1: home-field opening + miner/carrier rotation.

Plan
  1. Opening: mine the small ore field next to our vault. Ore mined within 1 tile of the vault
     banks itself, so this pays for the expedition with zero hauling.
  2. Expedition: pick the richest known ore cluster ("the field"). Send only as many miners there
     as our carriers can actually haul home (worked out from the round-trip distance), keep the
     rest on the home field. Standards guard the field, a scout keeps lookout and scans it once.
  3. Carriers rotate: drive to a loaded field miner, fill up, go home, repeat.
  4. Safety: carriers with cargo and unguarded miners/scouts run home when enemies get close.
  5. Endgame: stop spending near the end and bring every bit of cargo home before the last turn
     (cargo still on a rover when the game ends does not count).

RULE #1: stdout is for commands only. Debug output goes to stderr via log().
"""
import sys
import time
from collections import deque

DIRS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
UPGRADES = ["CARGO", "DRILL", "ARMOR", "WEAPON", "SENSOR"]

# ---------------------------------------------------------------- tunables (tweak these first)
HOME_RADIUS = 7            # ore within this distance of our vault counts as "home field"
FIELD_RADIUS = 2           # tiles around the field centre that belong to the field
ENEMY_VAULT_KEEPOUT = 2    # never path within turret range of an enemy vault
SPEND_CUTOFF = 60          # stop spawning / upgrading this many turns before the end
HOME_MARGIN = 6            # extra turns of slack when heading home for the endgame
DANGER_RADIUS = 3          # enemies this close make non-fighters think about running
GUARD_RADIUS = 5           # standards engage enemies this close to the field
COIN_RADIUS = 4            # detour this far for dropped coins
MIN_COINS = 15             # ...but only if the pile is worth it
CARRIER_FULL = 0.85        # a carrier heads home once this full
BFS_NODE_CAP = 6000        # keeps a single path search cheap on big maps
TIME_BUDGET = 0.6          # fraction of turn_ms we allow ourselves before going lazy

# First rovers to buy, in order. After that we keep the ratios balanced (see pick_spawn).
BUILD_ORDER = ["MINER", "MINER", "CARRIER", "SCOUT", "MINER", "CARRIER",
               "STANDARD", "MINER", "CARRIER", "STANDARD"]


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def read_block():
    lines = []
    for raw in sys.stdin:
        line = raw.strip()
        if line == "END":
            return lines
        lines.append(line)
    sys.exit(0)  # engine closed stdin: game over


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

        # Memory that persists across turns (we only see what's in vision each turn).
        self.tile = {}       # (x, y) -> '#' rock, '.' open, 'H' known mine, '~' oil, 'P' portal
        self.ore = {}        # (x, y) -> last seen ore
        self.coins = {}      # (x, y) -> last seen dropped coins
        self.portals = {}
        self.spawned = 0
        self.field = None    # centre of the cluster we are expedition-mining
        self.field_turn = -99
        self.scanned = set() # field centres we already paid to scan
        self.role = {}       # rover id -> "field" | "home" (miners only)
        self.carrier_state = {}  # carrier id -> "load" | "haul"

        # Turret keep-out zone, computed once.
        self.keepout = set()
        for (vx, vy) in self.enemy_vaults:
            r = ENEMY_VAULT_KEEPOUT
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if abs(dx) + abs(dy) <= r:
                        self.keepout.add((vx + dx, vy + dy))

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
            r = {"id": int(rid), "owner": int(owner), "x": int(x), "y": int(y), "hp": int(hp),
                 "cargo": int(cargo), "cls": cls, "stuck": stuck == "1"}
            r["pos"] = (r["x"], r["y"])
            (self.my_rovers if r["owner"] == self.me else self.enemies).append(r)
        for _ in range(int(next(it).split()[1])):
            x, y, t, o, c = next(it).split()
            pos = (int(x), int(y))
            self.tile[pos] = t
            self.ore[pos] = int(o)
            self.coins[pos] = int(c)
        for _ in range(int(next(it).split()[1])):
            ax, ay, bx, by = map(int, next(it).split())
            self.portals[(ax, ay)] = (bx, by)
            self.portals[(bx, by)] = (ax, ay)
        for _ in range(int(next(it).split()[1])):
            log(f"[turn {self.turn}] engine warning: {next(it)}")
        # Coins we can see vanish once picked up; forget piles we no longer see as non-zero.
        self.coins = {p: c for p, c in self.coins.items() if c > 0}

    # ------------------------------------------------------------------ helpers
    def level(self, name):
        return self.players[self.me]["levels"].get(name, 0)

    def stat(self, cls, key):
        if cls == "STANDARD":
            return 100 if key in ("hp", "cargo", "mine", "attack") else 0
        return self.cfg.get(f"{cls.lower()}_{key}", 100)

    def cost(self, cls):
        return self.cfg["spawn_cost"] if cls == "STANDARD" else self.cfg[f"{cls.lower()}_cost"]

    def cargo_cap(self, r):
        base = self.cfg.get("base_cargo", 60) + self.cfg.get("up_cargo", 30) * self.level("CARGO")
        return base * self.stat(r["cls"], "cargo") // 100

    def mine_rate(self, cls):
        """Approximate ore per turn, used only for planning."""
        base = 10 + 5 * self.level("DRILL")
        return base * self.stat(cls, "mine") // 100

    def upgrade_cost(self, lv):
        return self.cfg.get(f"up_cost_{lv}", {1: 150, 2: 300, 3: 600}.get(lv, 10 ** 9))

    def turns_left(self):
        return self.max_turns - self.turn

    def out_of_time(self):
        budget = self.cfg.get("turn_ms", 100) / 1000.0 * TIME_BUDGET
        return time.time() - self.t0 > budget

    def deposit_tile(self, c):
        """Ending a turn here banks our cargo. Never the vault itself: that would block spawns."""
        return c != self.home and dist(c, self.home) <= self.cfg.get("deposit_range", 1)

    def passable(self, pos, blocked, avoid_oil):
        x, y = pos
        if not (0 <= x < self.W and 0 <= y < self.H):
            return False
        t = self.tile.get(pos, ".")
        if t in "#H" or pos in blocked or pos in self.keepout:
            return False
        if avoid_oil and t == "~":
            return False
        return True

    def bfs_step(self, start, is_goal, blocked):
        """First direction on a shortest path to any goal cell. Tries to avoid oil first."""
        if is_goal(start):
            return None
        for avoid_oil in (True, False):
            seen = {start: None}
            q = deque([start])
            while q and len(seen) < BFS_NODE_CAP:
                cur = q.popleft()
                for d, (dx, dy) in DIRS.items():
                    nxt = (cur[0] + dx, cur[1] + dy)
                    if nxt in seen or not self.passable(nxt, blocked, avoid_oil):
                        continue
                    seen[nxt] = d if cur == start else seen[cur]
                    if is_goal(nxt):
                        return seen[nxt]
                    q.append(nxt)
        return None

    # ------------------------------------------------------------------ planning
    def home_ore(self):
        return [c for c, o in self.ore.items()
                if o > 0 and dist(c, self.home) <= HOME_RADIUS and self.tile.get(c) not in "~H"]

    def field_score(self, c):
        return self.field_ore(c) / (1 + 0.08 * dist(c, self.home))

    def pick_field(self):
        """Richest known ore cluster outside the home field, discounted by distance from home.
        Sticky: we only move to a new field when it is clearly better (walking costs turns)."""
        if self.turn - self.field_turn < 10 and self.field:
            return
        self.field_turn = self.turn
        best, best_score = None, 0
        rich = [c for c, o in self.ore.items() if o > 0 and dist(c, self.home) > HOME_RADIUS
                and all(dist(c, ev) > 6 for ev in self.enemy_vaults)]
        for c in rich:
            score = self.field_score(c)
            if score > best_score:
                best, best_score = c, score
        current = self.field_score(self.field) if self.field else 0
        if best and (current < 40 or best_score > 1.5 * current):
            if best != self.field:
                log(f"[turn {self.turn}] field -> {best} (score {best_score:.0f}, was {current:.0f})")
            self.field = best

    def field_ore(self, centre):
        return sum(o for c, o in self.ore.items()
                   if o > 0 and dist(c, centre) <= FIELD_RADIUS and self.tile.get(c) not in "~H")

    def in_field(self, c):
        return self.field is not None and dist(c, self.field) <= FIELD_RADIUS

    def carriers_per_miner(self):
        """How many carriers one field miner keeps busy: ore mined per round trip / carrier cargo."""
        if not self.field:
            return 99
        round_trip = 2 * dist(self.home, self.field) + 4
        ccap = (self.cfg.get("base_cargo", 60) + self.cfg.get("up_cargo", 30) * self.level("CARGO")) \
            * self.stat("CARRIER", "cargo") // 100
        return max(0.5, self.mine_rate("MINER") * round_trip / max(1, ccap))

    def assign_roles(self, miners, carriers):
        """Up to 2 miners work the home field while it has ore (no hauling needed there);
        everyone else goes to the field. Field miners walk their own ore home when no carrier
        is close, so a carrier shortage slows them down instead of idling them."""
        alive = {m["id"] for m in miners}
        self.role = {k: v for k, v in self.role.items() if k in alive}
        if not self.field:
            for m in miners:
                self.role[m["id"]] = "home"
            return
        home_slots = min(2, len(self.home_ore()) // 2)
        want = max(0, len(miners) - home_slots)
        current = [m for m in miners if self.role.get(m["id"]) == "field"]
        others = sorted((m for m in miners if self.role.get(m["id"]) != "field"),
                        key=lambda m: dist(m["pos"], self.field))
        while len(current) > want:
            self.role[current.pop()["id"]] = "home"
        while len(current) < want and others:
            m = others.pop(0)
            self.role[m["id"]] = "field"
            current.append(m)
        for m in others:
            self.role.setdefault(m["id"], "home")

    def pick_spawn(self, counts):
        if self.spawned < len(BUILD_ORDER):
            return BUILD_ORDER[self.spawned]
        # After the opening: carriers sized to the haul distance but capped at 2 per miner
        # (field miners haul their own ore when short), ~1 standard per 2 miners.
        miners, carriers = counts.get("MINER", 0), counts.get("CARRIER", 0)
        standards, scouts = counts.get("STANDARD", 0), counts.get("SCOUT", 0)
        if self.field and carriers < miners * min(self.carriers_per_miner(), 2):
            return "CARRIER"
        if standards < (miners + 1) // 2:
            return "STANDARD"
        if scouts < 1:
            return "SCOUT"
        return "MINER"

    # ------------------------------------------------------------------ strategy
    def decide(self):
        cmds = []
        bank = self.players[self.me]["bank"]
        mine_ids = {r["id"] for r in self.my_rovers}
        by_cls = {}
        for r in self.my_rovers:
            by_cls.setdefault(r["cls"], []).append(r)
        counts = {k: len(v) for k, v in by_cls.items()}
        miners = by_cls.get("MINER", [])
        carriers = by_cls.get("CARRIER", [])

        self.pick_field()
        self.assign_roles(miners, carriers)
        field_miners = [m for m in miners if self.role.get(m["id"]) == "field"]
        if self.turn % 25 == 0:
            log(f"[turn {self.turn}] bank {bank} counts {counts} field {self.field} "
                f"field_miners {len(field_miners)} carriers "
                f"{[(c['cargo'], self.carrier_state.get(c['id'])) for c in carriers]} "
                f"miner_cargo {[(m['cargo'], self.role.get(m['id'])) for m in miners]}")

        # ---- team commands: spawn + upgrade (never in the last SPEND_CUTOFF turns)
        spending = self.turns_left() > SPEND_CUTOFF
        vault_busy = any(r["pos"] == self.home for r in self.my_rovers + self.enemies)
        if spending and not vault_busy and len(self.my_rovers) < self.cfg.get("max_rovers", 40):
            want = self.pick_spawn(counts)
            if bank >= self.cost(want):
                cmds.append(f"S {want}")
                bank -= self.cost(want)
                self.spawned += 1
        if spending:
            up = self.pick_upgrade(counts, bank)
            if up:
                cmds.append(f"U {up}")
                bank -= self.upgrade_cost(self.level(up) + 1)

        # ---- movement bookkeeping
        claimed = {r["pos"] for r in self.my_rovers + self.enemies}
        final = {r["id"]: r["pos"] for r in self.my_rovers}  # where each of our rovers ends up
        incoming = {}                                        # carrier id -> ore promised this turn
        acted = set()

        def go(r, goal):
            if r["stuck"]:
                return False
            pos = r["pos"]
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

        def go_home(r):
            # All deposit tiles taken? Queue as close to the vault as we can instead of freezing.
            if go(r, self.deposit_tile):
                return True
            here = dist(r["pos"], self.home)
            return go(r, lambda c: c != self.home and dist(c, self.home) < here)

        def danger(r, radius=DANGER_RADIUS):
            """Enemies within radius, and whether our standards nearby outnumber them."""
            near = [e for e in self.enemies if dist(e["pos"], r["pos"]) <= radius]
            guards = [s for s in by_cls.get("STANDARD", []) if dist(s["pos"], r["pos"]) <= radius + 1]
            return near, len(guards) >= len(near)

        def endgame(r):
            # Paths are longer than straight-line distance and rovers queue at the vault, so the
            # safety margin grows with how far out the rover is.
            d = dist(r["pos"], self.home)
            return self.turns_left() <= d + HOME_MARGIN + d // 3

        def attack_adjacent(r):
            rng = self.cfg.get("attack_range", 1)
            targets = [e for e in self.enemies if dist(e["pos"], r["pos"]) <= rng]
            if not targets:
                return False
            # Focus the weakest; prefer loaded haulers (their cargo drops as coins we can grab).
            t = min(targets, key=lambda e: (e["hp"], -e["cargo"]))
            cmds.append(f"A {r['id']} {t['id']}")
            return True

        def grab_coins(r):
            room = self.cargo_cap(r) - r["cargo"]
            if room <= 0:
                return False
            near = [c for c, v in self.coins.items()
                    if v >= MIN_COINS and dist(c, r["pos"]) <= COIN_RADIUS and c not in claimed]
            if not near:
                return False
            return go(r, lambda c: c in near)

        # Processing order matters: carriers move first so miners know where they'll be for transfers.
        order = (by_cls.get("STANDARD", []) + by_cls.get("SCOUT", []) + carriers + miners)
        for r in order:
            if self.out_of_time():
                # Running late: keep the cheapest useful action and stop thinking.
                if r["cls"] != "CARRIER" and self.ore.get(r["pos"], 0) > 0 \
                        and r["cargo"] < self.cargo_cap(r):
                    cmds.append(f"X {r['id']}")
                continue
            cls = r["cls"]
            if cls == "STANDARD":
                self.act_standard(r, cmds, go, go_home, attack_adjacent, grab_coins, endgame, field_miners)
            elif cls == "SCOUT":
                self.act_scout(r, cmds, go, go_home, danger, endgame, bank)
                if cmds and cmds[-1].startswith(f"R {r['id']}"):
                    bank -= self.cfg.get("scan_cost", 25)
            elif cls == "CARRIER":
                self.act_carrier(r, go, go_home, danger, grab_coins, endgame, field_miners, miners)
            else:  # MINER
                self.act_miner(r, cmds, go, go_home, danger, attack_adjacent, endgame,
                               carriers, final, incoming)
        return cmds

    def pick_upgrade(self, counts, bank):
        # Hauling is the bottleneck, so CARGO (carriers get 3x) comes first, then ARMOR.
        keep = 120  # never drain the bank to zero for an upgrade
        for name, need in (("CARGO", counts.get("CARRIER", 0) >= 2),
                           ("ARMOR", len(self.my_rovers) >= 8),
                           ("CARGO", counts.get("CARRIER", 0) >= 4),
                           ("DRILL", counts.get("MINER", 0) >= 4)):
            lv = self.level(name)
            if need and lv < self.cfg.get("max_level", 3) and bank >= self.upgrade_cost(lv + 1) + keep:
                return name
        return None

    # ------------------------------------------------------------------ roles
    def act_standard(self, r, cmds, go, go_home, attack_adjacent, grab_coins, endgame, field_miners):
        if attack_adjacent(r):
            return
        if r["cargo"] > 0 and endgame(r):
            go_home(r)
            return
        # Chase enemies that come near our field miners (or our vault when we have no field).
        anchor = self.field if field_miners else self.home
        threats = [e for e in self.enemies if dist(e["pos"], anchor) <= GUARD_RADIUS + FIELD_RADIUS]
        if threats:
            tgt = min(threats, key=lambda e: dist(e["pos"], r["pos"]))
            if go(r, lambda c: dist(c, tgt["pos"]) <= 1):
                return
        if grab_coins(r):
            return
        # Early on (and whenever the home field still has ore and nobody is threatening the
        # field) a standard earns more mining at home than standing guard.
        if self.home_ore() and (len(field_miners) < 2 or not self.enemies):
            self.mine_or_deposit(r, cmds, go, go_home, self.home_ore())
            return
        if field_miners:
            # Stand guard on the side of the field facing the nearest enemy vault.
            ev = min(self.enemy_vaults, key=lambda v: dist(v, self.field)) if self.enemy_vaults else self.field
            post = lambda c: dist(c, self.field) <= FIELD_RADIUS + 2 and dist(c, ev) < dist(self.field, ev)
            if not post(r["pos"]):
                go(r, post)
            return
        # No expedition yet: earn money on the home field.
        self.mine_or_deposit(r, cmds, go, go_home, self.home_ore())

    def act_scout(self, r, cmds, go, go_home, danger, endgame, bank):
        if r["cargo"] > 0 and endgame(r):
            go_home(r)
            return
        near, guarded = danger(r)
        if near and not guarded:
            go(r, lambda c: dist(c, self.home) < dist(r["pos"], self.home))
            return
        if self.field and self.field not in self.scanned and dist(r["pos"], self.field) <= 2 \
                and bank >= self.cfg.get("scan_cost", 25) + 50:
            cmds.append(f"R {r['id']}")
            self.scanned.add(self.field)
            return
        if self.field and self.field not in self.scanned:
            go(r, lambda c: dist(c, self.field) <= 2)
            return
        if self.field:
            # Lookout: sit a few tiles past the field toward the enemy.
            ev = min(self.enemy_vaults, key=lambda v: dist(v, self.field)) if self.enemy_vaults else self.field
            post = lambda c: 3 <= dist(c, self.field) <= 5 and dist(c, ev) < dist(self.field, ev)
            if not post(r["pos"]):
                go(r, post)
            return
        # No field yet: explore the nearest unknown ground.
        go(r, lambda c: any((c[0] + dx, c[1] + dy) not in self.tile for dx, dy in DIRS.values()))

    def act_carrier(self, r, go, go_home, danger, grab_coins, endgame, field_miners, miners):
        cap = self.cargo_cap(r)
        state = self.carrier_state.get(r["id"], "load")
        near, guarded = danger(r)
        if r["cargo"] >= cap * CARRIER_FULL or endgame(r) or (near and not guarded and r["cargo"] > 0):
            state = "haul"
        if state == "haul" and r["cargo"] == 0:
            state = "load"
        self.carrier_state[r["id"]] = state
        if state == "haul":
            go_home(r)
            return
        if self.deposit_tile(r["pos"]) and r["cargo"] == 0 and (endgame(r) or not field_miners):
            # Nothing to haul right now: don't block the vault entrance.
            go(r, lambda c: c != self.home and not self.deposit_tile(c) and 2 <= dist(c, self.home) <= 4)
            return
        if near and not guarded:
            go(r, lambda c: dist(c, self.home) < dist(r["pos"], self.home))
            return
        if grab_coins(r):
            return
        # Serve loaded field miners first, then home miners, then wait at the field.
        loaded = [m["pos"] for m in field_miners if m["cargo"] > 0] or \
                 [m["pos"] for m in miners if m["cargo"] > 0 and dist(m["pos"], self.home) > 1]
        if loaded:
            if not any(dist(r["pos"], m) <= 1 for m in loaded):
                go(r, lambda c: any(dist(c, m) == 1 for m in loaded))
            return
        if self.field and dist(r["pos"], self.field) > FIELD_RADIUS + 1:
            go(r, lambda c: dist(c, self.field) <= FIELD_RADIUS + 1)

    def act_miner(self, r, cmds, go, go_home, danger, attack_adjacent, endgame, carriers, final, incoming):
        cap = self.cargo_cap(r)
        if endgame(r):
            if r["cargo"] > 0:
                go_home(r)
            return
        near, guarded = danger(r)
        if near and not guarded:
            # Run. A miner with cargo dying hands the enemy coins and a bounty.
            if not go(r, lambda c: dist(c, self.home) < dist(r["pos"], self.home)):
                attack_adjacent(r)
            return
        # Hand ore to a carrier that will be next to us after this turn's moves.
        if r["cargo"] > 0:
            for c in carriers:
                room = self.cargo_cap(c) - c["cargo"] - incoming.get(c["id"], 0)
                if room > 0 and dist(final[c["id"]], final[r["id"]]) <= self.cfg.get("transfer_range", 1) \
                        and self.carrier_state.get(c["id"]) == "load" \
                        and (r["cargo"] >= cap // 2 or self.ore.get(r["pos"], 0) == 0):
                    cmds.append(f"T {r['id']} {c['id']}")
                    incoming[c["id"]] = incoming.get(c["id"], 0) + min(room, r["cargo"])
                    return
        if self.role.get(r["id"]) == "field" and self.field:
            targets = [c for c, o in self.ore.items()
                       if o > 0 and self.in_field(c) and self.tile.get(c) not in "~H"]
            if r["cargo"] >= cap:
                # Full: wait only if a carrier with room is close; otherwise walk it home ourselves.
                close = [c for c in carriers if self.carrier_state.get(c["id"]) == "load"
                         and self.cargo_cap(c) - c["cargo"] > 0 and dist(c["pos"], r["pos"]) <= 4]
                if not close:
                    go_home(r)
                return
            if self.ore.get(r["pos"], 0) > 0 and self.in_field(r["pos"]):
                cmds.append(f"X {r['id']}")
            elif targets:
                go(r, lambda c: c in targets and c not in final.values())
            else:
                self.mine_or_deposit(r, cmds, go, go_home, self.home_ore())
            return
        self.mine_or_deposit(r, cmds, go, go_home, self.home_ore())

    def mine_or_deposit(self, r, cmds, go, go_home, ore_tiles):
        """Home-field loop: mine, walk home when full. Tiles next to the vault bank every turn,
        except near the end of the game, when we keep them clear for rovers coming home."""
        cap = self.cargo_cap(r)
        rush = self.turns_left() <= 25
        if rush:
            ore_tiles = [c for c in ore_tiles if not self.deposit_tile(c)]
        if r["cargo"] >= cap:
            go_home(r)
            return
        if self.ore.get(r["pos"], 0) > 0 and r["pos"] != self.home and self.tile.get(r["pos"]) != "~" \
                and not (rush and self.deposit_tile(r["pos"])):
            cmds.append(f"X {r['id']}")
            return
        if r["cargo"] == 0 and self.deposit_tile(r["pos"]) and not ore_tiles:
            # Empty and idle on a deposit tile: step aside so others can bank.
            if go(r, lambda c: c != self.home and not self.deposit_tile(c) and dist(c, self.home) <= 4):
                return
        if r["cargo"] > 0 and self.deposit_tile(r["pos"]) is False and not ore_tiles:
            go_home(r)
            return
        if ore_tiles:
            # Prefer tiles where we bank automatically (within 1 of the vault).
            best = [c for c in ore_tiles if self.deposit_tile(c)] or ore_tiles
            if go(r, lambda c: c in best and c != self.home):
                return
        if r["cargo"] > 0:
            go_home(r)
            return
        # Nothing known nearby: explore.
        go(r, lambda c: any((c[0] + dx, c[1] + dy) not in self.tile for dx, dy in DIRS.values()))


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