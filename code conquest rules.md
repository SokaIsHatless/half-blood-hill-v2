# **Overview**

Write one program that commands a fleet of rovers: mine ore, haul it home, fight over the rich ground and raid enemy vaults. The team with the most ore in its bank when the dust settles wins.

T200

A real 1v1 game on a 24×24 map: Forge (blue) runs miners and carriers, Raiders (orange) hunt them. Replayed on a loop.

## **The game in one minute**

* Each team starts with **2 rovers** and **100 ore** next to its **vault**.  
* Every turn your program reads what its rovers can see and answers with one command per rover: move, mine, attack, hand over cargo or scan for mines.  
* Ore you carry home goes into your **bank**. The bank is both your **score** and your **money**: you spend it on new rovers and upgrades.  
* Games last up to **300 turns**. Prelim games are **1v1**.

## **What's in the game**

* **Four [rover classes](https://code-conquest.shaastra.org/rules/rovers):** Standard, Miner, Carrier and Scout, each with different stats.  
* [**Transfers**](https://code-conquest.shaastra.org/rules/transfers)**:** rovers can hand cargo to each other.  
* **Special tiles:** [oil](https://code-conquest.shaastra.org/rules/oil) costs an extra turn, [portals](https://code-conquest.shaastra.org/rules/portals) link two tiles, and [mines](https://code-conquest.shaastra.org/rules/mines) are hidden until sensed or scanned.  
* [**Combat**](https://code-conquest.shaastra.org/rules/combat)**:** destroying a rover pays a bounty and drops its cargo as coins. [Vaults](https://code-conquest.shaastra.org/rules/vaults-and-raids) have turrets and can be raided.

## **Next steps**

* New here? Follow the [Quickstart](https://code-conquest.shaastra.org/rules/quickstart) to run your first game locally.  
* Read the rules page by page, starting with [The map](https://code-conquest.shaastra.org/rules/the-map).  
* Writing a bot? The [Bot API](https://code-conquest.shaastra.org/rules/bot-api) describes exactly what your program reads and writes.

# **Quickstart**

From zero to a running game in five minutes.

## **1\. Get the engine**

The engine is a single C++17 program. [Download the starter kit](https://code-conquest.shaastra.org/downloads/code-conquest-starter-kit.zip), unzip it, and build the engine from its Engine/ folder:

```
cd Engine
make
```

## **2\. Pick a starter bot**

Engine/starter\_bots/ has two bots to copy:

* python/ uses every mechanic: rover classes, transfers, scans and coin pickups.  
* cpp/ is a minimal all-Standard bot that mines, fights and grabs coins.

Build the C++ one first with make \-C starter\_bots/cpp.

A bot is a folder with a bot.cmd file: one line, the command that starts your program.

```
python3 bot.py
```

## **3\. Play a game**

```
./conquest mybot starter_bots/cpp
./conquest -s 42 mybot starter_bots/cpp          # a different map
```

The engine prints the result and writes replay.json. Your bot's stderr goes to logs/.

**Note:** The same seed with the same bots always produces the same game.

## **4\. Watch the replay**

Open the [Viewer](https://code-conquest.shaastra.org/viewer) and drop replay.json onto it. You can scrub turns, follow any team's fog of war and hover tiles to inspect them.

## **5\. Go further**

* Speed up your loop with the [cq command-line tool](https://code-conquest.shaastra.org/rules/cli) or the [VS Code extension](https://code-conquest.shaastra.org/rules/vscode).  
* When you're happy with your bot, follow [Submitting your bot](https://code-conquest.shaastra.org/rules/submitting).

# **The map**

Every team plays on the same terrain: maps are mirrored so nobody gets a better start.

## **Size and symmetry**

* Maps are **32×32** by default (the engine supports 16 to 96 tiles a side).  
* Tournament maps vary in size, from 24×40 up to 48×32 (see [Format and scoring](https://code-conquest.shaastra.org/rules/format)).  
* Maps are rotated by 180°, so both teams' surroundings are identical.  
* Each team's **vault** sits near a corner, with a guaranteed corridor to the centre.

## **Tiles**

| Tile | What it does |
| :---- | :---- |
| Ground | Open terrain. |
| Rock | Impassable. A move into rock is refused. |
| Ore | Crystals you can mine. Clusters all over, a rich contested field in the centre and a small field next to each vault. |
| [Oil](https://code-conquest.shaastra.org/rules/oil) | A rover that drives onto oil can't move on its next turn. |
| [Portal](https://code-conquest.shaastra.org/rules/portals) | Linked pairs: step in, come out of the other one. |
| [Mine](https://code-conquest.shaastra.org/rules/mines) | Hidden. 60 damage to the rover that steps on it, then gone. |
| Dropped coins | Cargo from destroyed rovers. Stop on it to pick it up. |
| [Vault](https://code-conquest.shaastra.org/rules/vaults-and-raids) | Your base. Rovers spawn here, cargo is deposited here, and it has a turret. |

**Note:** You only see tiles near your rovers and vault. See [Vision](https://code-conquest.shaastra.org/rules/vision).

# **Rovers**

Every rover runs the same program, yours, but comes in four classes with different strengths.

T7

Every class runs the same bot program.

## **Spawning**

* Spawn at your vault with S \<CLASS\> (just S means STANDARD).  
* One spawn per turn, and only if your vault tile is empty.  
* At most **40 rovers** per team.

## **Classes**

| Class | Cost | HP | Cargo | Mines | Attack | Vision | Special |
| :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- |
| **Standard** | 100 | 100 | 60 | 10 | 20 | 4 | The fighter. |
| **Miner** | 115 | 80 | 84 | 20 | 10 | 4 | Mines twice as fast. |
| **Carrier** | 75 | 120 | 180 | can't | 10 | 4 | Pairs with miners through [transfers](https://code-conquest.shaastra.org/rules/transfers). |
| **Scout** | 70 | 60 | 30 | 5 | 10 | 7 | Senses [mines](https://code-conquest.shaastra.org/rules/mines) within 2 tiles. |

[Upgrades](https://code-conquest.shaastra.org/rules/upgrades) scale with the class: a Carrier gets 3× the Cargo upgrade, a Miner 2× the Drill upgrade.

# **Movement**

M \<id\> N\|E\|S\|W moves a rover one tile. Everyone moves at the same time.

T5

One steps aside and both get through.

## **Rules**

* Moves into rock or off the map are refused.  
* Moving onto a tile where another rover stays put is refused.  
* If two rovers try to enter the same tile, **neither moves**.  
* If two rovers try to swap places, **neither moves**.  
* Moving into a tile another rover is leaving is fine.  
* A rover that entered [oil](https://code-conquest.shaastra.org/rules/oil) last turn can't move this turn.  
* Stepping onto a [portal](https://code-conquest.shaastra.org/rules/portals) moves you to its partner.

**Note:** These collision rules apply to your own rovers too.

# **Mining and depositing**

Ore only counts once it's in your bank.

T6

The Miner already has 60 and heads home.

## **Mining**

* X \<id\> mines the tile the rover stands on.  
* A Standard mines **10** per turn, a Miner **20**, a Scout 5; Carriers can't mine. The Drill [upgrade](https://code-conquest.shaastra.org/rules/upgrades) adds more.  
* Mining stops when the tile is empty or the rover's cargo is full.

## **Depositing**

* Cargo is deposited **automatically** when a rover ends its turn within **1 tile** of your vault.  
* Deposited ore goes into your bank: your score and your money.  
* Cargo still on a rover when the game ends **doesn't count**.

# **Transfers**

T \<id\> \<target\> \[amount\] hands cargo to one of your own rovers within 1 tile.

T6

The Miner keeps mining.

## **Rules**

* The target must be your own rover, within **1 tile** (Manhattan distance).  
* Without an amount, the rover gives as much as the target can hold.  
* Transfers happen **after movement and mining**, so a carrier can drive up and receive cargo in the same turn.  
* Transfers resolve in increasing rover id, so ore can be passed along a chain in one turn.  
* Giving is the rover's action for the turn; receiving is free.

# **Oil**

Oil slicks slow down anything that drives into them.

T6

Off the oil.

## **Rules**

* A rover that **moves onto** oil is **stuck** on its next turn: move commands are refused.  
* Stuck rovers can still mine, attack, transfer or scan.  
* Standing still on oil doesn't re-stick you; only entering it does.  
* Bots see oil as \~ and a stuck flag on each rover.

# **Portals**

Portals come in linked pairs. Step in, come out somewhere else.

T1

A wall of rock splits the map. Portals come in numbered pairs.

## **Rules**

* A rover that **moves onto** a portal comes out of its partner on the same turn.  
* If the exit tile is occupied, the rover stays on the entrance and your bot gets a warning.  
* Standing on a portal doesn't trigger it; you have to step onto it.  
* Each team gets the same number of portal pairs, mirrored like the rest of the map.  
* **You don't know where a portal leads** until one of your rovers has used it. After that, the pair appears in your PORTALS list every turn.

# **Mines and scanning**

Concealed mines are scattered around the map. You can't see them until you look.

Blue's view

T5

The revealed mine now shows on Blue's map.

## **Mines**

* A mine deals **60 damage** to the rover that moves onto it, then it's gone for everyone.  
* A Standard (100 hp) or a Miner (80 hp) survives one mine; a Scout (60 hp) doesn't.  
* Mines are never within 4 tiles of a vault, on oil or on a portal.

## **Finding them**

* **Sense:** Scouts sense mines within 2 tiles, and the Sensor [upgrade](https://code-conquest.shaastra.org/rules/upgrades) adds 1 to every rover's sensing range.  
* **Scan:** R \<id\> costs **25 ore** and reveals every mine within **6 tiles** of that rover for the rest of the game.  
* Known mines appear as H in your tile list.

# **Combat**

Rovers can attack enemies next to them. Kills pay.

T4

Attacks land at the same time; 2 attackers deal 40\.

## **Attacking**

* A \<id\> \<target\> attacks an enemy rover within **1 tile** (Manhattan distance).  
* Damage is the attacker's attack value: 20 for a Standard, 10 for the other classes, plus Weapon [upgrades](https://code-conquest.shaastra.org/rules/upgrades).  
* All attacks land at the same time, **from where rovers stood at the start of the turn**. Moving away doesn't dodge an attack that turn.  
* Several attackers on one target add up.

## **When a rover is destroyed**

* Its whole cargo drops on its tile as **coins**. Any rover that ends its turn there picks up as much as fits, no action needed.  
* The team that hit it gets the kill and a **bounty** of 60% of its build cost, paid straight into the bank. Rovers destroyed by mines or turrets pay no bounty.

# **Vaults and raids**

Your vault is where rovers spawn and cargo is banked. Enemy vaults can be raided.

T10

Stolen ore counts once it's deposited at home.

## **Turrets**

* Every vault shoots **every enemy rover within 2 tiles** for **10 damage per turn**.

## **Raids**

* An enemy rover standing **on** your vault steals up to **25 ore per turn** from your bank, up to its free cargo.  
* Stolen ore counts for the raider once it's deposited at its own vault.

You only see what's near your rovers and your vault. Everything else you have to remember.

Blue's view

T4

Scouts see 7 tiles instead of 4\.

## **Rules**

* Each rover and your vault see a circle of radius **4** (tiles with dx² \+ dy² ≤ r² \+ r).  
* Scouts see **7**; the Sensor [upgrade](https://code-conquest.shaastra.org/rules/upgrades) adds 1 per level.  
* Each turn you get every visible tile (terrain, ore, coins) and every visible rover.  
* Tiles outside vision aren't sent; you only receive what is in vision this turn.  
* Hidden [mines](https://code-conquest.shaastra.org/rules/mines) need sensing or scanning, not just vision.

# **Upgrades**

Team-wide upgrades bought with U \<NAME\>, one per turn. They last the whole game.

## **Costs**

Each upgrade has 3 levels. Levels 1, 2 and 3 cost **150**, **300** and **600** ore.

## **Effects (per level)**

| Upgrade | Effect |
| :---- | :---- |
| CARGO | \+30 cargo |
| DRILL | \+5 ore mined per turn |
| ARMOR | \+40 max HP; existing rovers are healed by the same amount |
| WEAPON | \+10 attack |
| SENSOR | \+1 vision and \+1 mine-sensing range |

Bonuses scale with each class's percentages (see [Config](https://code-conquest.shaastra.org/rules/config)): a Carrier gets 3× the Cargo bonus and no Drill bonus, a Miner 2× the Drill bonus, and Miners, Carriers and Scouts all get half the Weapon bonus.

# **The cq command-line tool**

Run matches, check and benchmark your bot, and watch replays, all from the terminal.

## **Install**

cq is in the tools/ folder of the [starter kit](https://code-conquest.shaastra.org/downloads/code-conquest-starter-kit.zip). It needs **Python 3.8+** and a C++ compiler (**g++** or clang++) to build the engine. It has no other dependencies.

**Note:** cq and the engine run on **Linux and macOS**. On Windows, use [WSL](https://learn.microsoft.com/windows/wsl/install) and do everything inside it.

```
pip install tools/code_conquest_cli-0.1.0-py3-none-any.whl
cq setup Engine          # once: remember the engine folder and build it
cq doctor                # checks python, compiler, engine and viewer
```

## **Your first match**

```
cq new mybot             # copy the Python starter bot (or: cq new mybot --lang cpp)
cq run mybot --open      # play it against the Python starter bot and open the replay
```

A bot is a folder with a bot.cmd file: one line, the command that starts your program, run inside the folder. python and cpp stand for the two starter bots. If your bot folder has a Makefile, cq runs make before every match.

## **Commands**

| Command | What it does |  |
| :---- | :---- | :---- |
| \`cq new mybot \[--lang python\\ | cpp\]\` | copy a starter bot into mybot/ |
| cq run mybot | one match against the Python starter bot |  |
| cq run mybot \--vs cpp | pick the opponent (python, cpp or a bot folder) |  |
| cq run mybot otherbot | two bots head to head (give 1, 2 or 4 bots) |  |
| cq run mybot \-s 7 \--size 40x24 \--turns 150 | choose the seed, map size and number of turns |  |
| cq run mybot \--set start\_bank=200 | override any [config](https://code-conquest.shaastra.org/rules/config) value (repeatable) |  |
| cq run mybot \--open | open the replay in your browser afterwards |  |
| cq bench mybot \--vs python \--vs cpp \-n 20 | 20 seeds from both seats per opponent: wins, losses, draws, win rate, scores, timeouts and which seeds you lost |  |
| cq check mybot | sanity-check before you submit: bot.cmd exists and runs, make works, two short games, crashes, timeouts, slow turns, engine warnings. Exits with code 1 on problems |  |
| cq view \[replay.json\] \[-t TURN\] | open a replay in the viewer (default: your last match); works offline |  |
| cq logs \[-p 0\] \[-n 50\] \[-w\] | your bot's stderr from the last match (\-w: only engine warnings) |  |
| cq matches | list recent matches in this folder |  |
| cq map \-s 7 \--size 40x24 | print the map for a seed |  |

## **Where things go**

Every match is saved under .cq/matches/\<time\>\_\<bots\>\_s\<seed\>/ in the folder you ran cq from: replay.json, results.json and logs/. Add .cq/ to your .gitignore. Set NO\_COLOR=1 to turn colours off. cq run \--json prints a machine-readable result.

cq finds the engine from \--engine DIR, then \$CQ\_ENGINE, then the folder saved by cq setup, then the current folder and its parents.

## **Practising on the tournament maps**

The starter kit includes the 20 tournament maps. From the kit's Engine/ folder:

```
python3 play_map.py --list                                  # the maps
python3 play_map.py m06 mybot starter_bots/cpp              # play map m06
```

The same map with the same bots always gives the same game.

## **Tips**

* Run cq bench before every submission: one lucky seed tells you little.  
* cq check is the quickest way to catch a bot that crashes or times out.  
* Read cq logs when a game goes wrong; print to **stderr** in your bot, never to stdout (stdout is the protocol).

[Previous](https://code-conquest.shaastra.org/rules/upgrades)

# **VS Code extension**

Run matches, check and benchmark your bot, and watch replays without leaving the editor.

## **Install**

The extension is tools/code-conquest-0.1.0.vsix in the [starter kit](https://code-conquest.shaastra.org/downloads/code-conquest-starter-kit.zip).

```
code --install-extension tools/code-conquest-0.1.0.vsix
```

Or in VS Code: **Extensions → ⋯ → Install from VSIX…**. It carries its own copy of [cq](https://code-conquest.shaastra.org/rules/cli), so you only need **python3** (3.8+) and **g++** on your PATH. Works on Linux, macOS and WSL (on Windows, open your folder with the WSL extension).

## **Set up**

1. Open your bot's folder (or the starter kit) in VS Code.  
2. Run **Code Conquest: Set Engine Folder…** and pick the Engine folder. You can skip this if the engine is inside your workspace, or if you already ran cq setup.  
3. Run **Code Conquest: Doctor** to check everything.

## **What you get**

* **Code Conquest sidebar** in the activity bar:

\- **Bots** lists every folder with a bot.cmd, with ▶ Run, ✓ Check and 📈 Benchmark buttons. \- **Matches** lists recent matches with their score, and a warning icon if a bot timed out or was eliminated. Click one to watch it.

* **Run a match** with ▶ in the editor title while a bot file is open, the status-bar button, or **Code Conquest: Run Match…** (pick your bot, the opponent and a seed). **Run Last Match Again** repeats it. The replay opens automatically and a notification offers **Replay** and **Logs**.  
* **Replay viewer** in a tab: the same viewer as the [website](https://code-conquest.shaastra.org/viewer). It opens .cq/matches/\*\*/replay.json files directly; for any other replay use **Open With… → Code Conquest Replay**. It follows your light or dark theme and reloads when the file changes.  
* **Check Bot** and **Benchmark Bot** run cq check and cq bench in a terminal.  
* **New Bot from Starter…** copies the Python or C++ starter bot.

## **Settings**

| Setting | Default |  |
| :---- | :---- | :---- |
| codeConquest.enginePath | empty | engine folder; empty means the one from cq setup or found in the workspace |
| codeConquest.defaultOpponent | python | python, cpp, or a bot folder in the workspace |
| codeConquest.seed | 1 | default seed |
| codeConquest.benchSeeds | 10 | seeds per opponent for Benchmark |
| codeConquest.openReplayAfterRun | true | open the replay when a match ends |
| codeConquest.extraArgs | \[\] | extra cq run arguments, e.g. \["--turns","150"\] |
| codeConquest.python | python3 | interpreter for the bundled CLI |
| codeConquest.cliPath | empty | use an installed cq instead of the bundled one |

Matches are saved in .cq/ in your workspace. Add it to .gitignore.

# **Submitting your bot**

How to upload your bot, and what we do with it.

## **Before you submit**

1. Run cq check mybot (see the [cq tool](https://code-conquest.shaastra.org/rules/cli)) or play a few games with ./conquest. Make sure the bot doesn't crash or time out.  
2. Make sure your bot **builds and runs from bot.cmd alone**. We run it the same way you do: the command in bot.cmd, inside your bot's folder. C++ bots need their Makefile and sources; we build them with make.  
3. Read [Limits](https://code-conquest.shaastra.org/rules/limits) for the time and memory your bot gets. Memory is measured before zipping.

## **Make the zip**

Zip your **bot folder**. bot.cmd must be at the top of the zip, or inside a single folder at the top.

```
cd mybot
zip -r ../mybot.zip .
```

or zip the folder itself: zip \-r mybot.zip mybot/.

| Rule | Limit |
| :---- | :---- |
| File type | one .zip per upload |
| Zip size | 1 MB |
| Unzipped size | 2 MB |
| Files | 50 |
| Required | bot.cmd (top level or inside one folder) |
| Not allowed | encrypted zips, symlinks, paths with .. |

Don't include build outputs, .cq/ match folders, replays or node\_modules. Keep it small.

## **Upload**

1. [Log in](https://code-conquest.shaastra.org/login) and open the [Submit](https://code-conquest.shaastra.org/submit) page.  
2. Drop your .zip, choose **Python** or **C++**, add an optional note for your team, and press **Upload submission**.  
3. Your first upload becomes **active** automatically. After that, uploads are saved but don't replace your active bot until you press **Make active** on the one you want.

## **Limits and history**

* **6 uploads per team per hour.**  
* We keep your **newest 20** uploads; older ones are deleted. Your active submission is never deleted.  
* Anyone on the team can upload and choose the active bot.  
* Uploads open when prelims start. Until then the page shows that submissions are locked.

## **What happens next**

We run each team's **active** submission against the others in ranked 1v1 matches and update the [leaderboard](https://code-conquest.shaastra.org/leaderboard) by hand after each round, so it doesn't change the moment you upload. During the first days of prelims we also email you the replays of your matches. See [Format](https://code-conquest.shaastra.org/rules/format) for how pairing and scoring work.

**Tip:** Submit early and often. You can always switch back to an older submission with **Make active**.

# **Format and scoring**

How games are won, and how the competition is structured.

## **Winning a game**

* A game lasts up to **300 turns**, or until one team is eliminated.  
* If one team is eliminated, the other wins. Otherwise the higher **bank** wins.  
* Ties go to total ore deposited over the game, then rovers alive.

## **Elimination**

A team is eliminated when:

* it's **wiped out**: no rovers left and not enough ore for the cheapest rover;  
* its bot crashes or stops reading input;  
* it times out more than 3 times (see [Limits](https://code-conquest.shaastra.org/rules/limits)).

Once a team is eliminated the game ends and the other team wins.

## **The competition**

* Prelim games are **1v1**. Pairing is Elo based. The finals are a free-for-all among the top teams.  
* A match is a series of games on different maps. The team that wins the most games wins the match.  
* Games are played on a fixed set of **20 tournament maps**, square and rectangular (from 24×40 up to 48×32). They are listed in the starter kit (Engine/maps/maps.json) so you can practise on every one. Every map is symmetric, so both sides get the same layout.  
* Prelims run **Dec 4–10**. The **finals are on Jan 4**; details will be announced later.

# **Conduct**

Play fair, and help keep the game fun for everyone.

* One account per person and one team per person.  
* No attempts to break, slow down or escape the game engine sandbox.  
* Organisers may disqualify bots that exploit engine bugs. Report bugs instead.  
* Be respectful to other participants and organisers.

