#!/usr/bin/env python3
"""Real-engine benchmark on the 20 tournament maps, both seats.
usage: python3 rbench.py BOT OPP [OPP...] [--maps m01,m02] [-j N]"""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

here = os.path.dirname(os.path.abspath(__file__))
maps = json.load(open(os.path.join(here, "maps", "maps.json")))["maps"]
args = sys.argv[1:]
jobs = os.cpu_count() or 4
pick = None
if "-j" in args:
    i = args.index("-j"); jobs = int(args[i + 1]); del args[i:i + 2]
if "--maps" in args:
    i = args.index("--maps"); pick = set(args[i + 1].split(",")); del args[i:i + 2]
bot, opps = args[0], args[1:]
if pick:
    maps = [m for m in maps if m["id"] in pick]


def play(task):
    m, opp, seat = task
    pair = [bot, opp] if seat == 0 else [opp, bot]
    with tempfile.TemporaryDirectory() as td:
        res = os.path.join(td, "r.json")
        subprocess.run([os.path.join(here, "conquest"), "-q", "-s", str(m["seed"]), "--width", str(m["width"]),
                        "--height", str(m["height"]), "--replay", "", "--results", res,
                        "--logs", os.path.join(td, "logs"), *pair],
                       capture_output=True, text=True, timeout=900, cwd=here)
        return m["id"], opp, seat, json.load(open(res))


tasks = [(m, o, s) for o in opps for m in maps for s in (0, 1)]
with ThreadPoolExecutor(jobs) as ex:
    results = list(ex.map(play, tasks))

first = results[0][3]
print("result keys:", list(first.keys()) if isinstance(first, dict) else type(first))
json.dump([[a, b, c, d] for a, b, c, d in results], open("/tmp/rbench_last.json", "w"))
