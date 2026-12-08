#!/usr/bin/env python3
"""Summarise /tmp/rbench_last.json (or a given file) from the bot's point of view."""
import json, sys
from collections import defaultdict
path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/rbench_last.json"
botname = sys.argv[2] if len(sys.argv) > 2 else "mybot"
rows = json.load(open(path))
by_opp = defaultdict(list)
for mid, opp, seat, r in rows:
    me, them = r["players"][seat], r["players"][1 - seat]
    by_opp[opp].append((mid, seat, me, them, r["winner"] == seat))
for opp, games in by_opp.items():
    w = sum(g[4] for g in games)
    sc = sum(g[2]["score"] for g in games) / len(games)
    osc = sum(g[3]["score"] for g in games) / len(games)
    mined = sum(g[2]["mined"] for g in games) / len(games)
    omined = sum(g[3]["mined"] for g in games) / len(games)
    lost = sum(g[2]["lost"] for g in games) / len(games)
    kills = sum(g[2]["kills"] for g in games) / len(games)
    to = sum(g[2]["timeouts"] for g in games); mx = max(g[2]["max_ms"] for g in games)
    elim = [f"{g[0]}s{g[1]}:{g[2]['reason']}" for g in games if g[2]["eliminated"]]
    print(f"vs {opp}: {w}/{len(games)} wins | score {sc:.0f} vs {osc:.0f} | mined {mined:.0f} vs {omined:.0f} | "
          f"lost {lost:.1f} kills {kills:.1f} | timeouts {to} max {mx}ms | eliminated {elim}")
    losses = [f"{g[0]}s{g[1]}({g[2]['score']}-{g[3]['score']})" for g in games if not g[4]]
    print("   losses:", " ".join(losses))
