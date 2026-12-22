#!/usr/bin/env python3
"""Generate the synthetic CSV fixtures the tests use.

Every file is made up. They recreate the shapes that broke v1.0 on real data
(game-level sports data with millisecond timestamps, player-rounds clustered by
event, a small gap buried in noise) without copying any real rows.

Deterministic: the same seed gives byte-identical files.

    python3 -I tests/fixtures/make_fixtures.py
"""

import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEAMS = [f"Team {c}{d}" for c in "ABCDEFGHIJKL" for d in "xyz"] + ["Draft Kings", "DraftKings"]


def write(name, header, rows):
    with open(HERE / name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def games_like(rng):
    """One row per game; many games share a kickoff time (a panel by date)."""
    rows = []
    gid = 401700000
    for season in range(2016, 2026):
        start = datetime(season, 8, 30, 16, 0)
        for week in range(1, 13):
            kickoff = start + timedelta(days=7 * (week - 1))
            for slot in range(12):
                gid += rng.randint(1, 40)
                t = kickoff + timedelta(hours=3 * (slot % 4))
                home, away = rng.sample(TEAMS[:36], 2)
                neutral = 1 if rng.random() < 0.08 else 0
                conf = "true" if rng.random() < 0.6 else "false"
                margin = int(round(rng.gauss(4 if not neutral else 0, 15)))
                if rng.random() < 0.02:
                    margin = -1
                if rng.random() < 0.02:
                    margin = -9
                prob = min(0.999, max(0.001, 0.5 + margin / 60 + rng.gauss(0, 0.1)))
                attendance = 0 if rng.random() < 0.05 else rng.randint(15000, 105000)
                rows.append([
                    gid, season, week, t.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    home, away, neutral, conf, "true",
                    1 if margin > 0 else 0, margin, f"{prob:.6f}", attendance,
                    3000 + TEAMS.index(home),
                ])
    write("games_like.csv",
          ["id", "season", "week", "startDate", "homeTeam", "awayTeam", "neutralSite",
           "conferenceGame", "completed", "homeWin", "margin", "homeWinProb", "attendance", "venueId"],
          rows)


def rounds_like(rng):
    """One row per player per round; wind is constant within an event (a cluster)."""
    players = [f"Player {i:03d}" for i in range(120)]
    pdga = {p: 40000 + 37 * i for i, p in enumerate(players)}
    skill = {p: rng.gauss(0, 3) for p in players}
    rows = []
    d0 = date(2021, 3, 1)
    for e in range(40):
        event = 50000 + e * 11
        day = d0 + timedelta(days=14 * e)
        windy = 1 if e % 3 == 0 else 0
        wind = round(rng.uniform(10, 18) if windy else rng.uniform(2, 9), 1)
        event_effect = rng.gauss(0, 2.5)
        field = rng.sample(players, 45)
        for rnd in (1, 2):
            for p in field:
                to_par = int(round(skill[p] + event_effect + 2.0 * windy + rng.gauss(0, 2.5)))
                rows.append([event, rnd, day.isoformat(), p, pdga[p], "MA1" if skill[p] < 0 else "MA3",
                             54 + to_par, to_par, wind, windy])
    write("rounds_like.csv",
          ["event", "round", "date", "player", "pdga", "division", "total", "to_par", "wind", "windy"],
          rows)


def daily_series(rng):
    """One row per day, a plain time series."""
    rows = []
    v = 100.0
    for i in range(365):
        v += rng.gauss(0, 1)
        rows.append([(date(2025, 1, 1) + timedelta(days=i)).isoformat(), f"{v:.2f}"])
    write("daily_series.csv", ["date", "value"], rows)


def noise_gap(rng):
    """Two groups: 'tiny' differs by 0.04 in noise with sd 1; 'solid' by 1.0."""
    rows = []
    for i in range(300):
        rows.append(["a", "tiny", f"{rng.gauss(1.66, 1):.3f}"])
        rows.append(["b", "tiny", f"{rng.gauss(1.62, 1):.3f}"])
        rows.append(["a", "solid", f"{rng.gauss(2.0, 1):.3f}"])
        rows.append(["b", "solid", f"{rng.gauss(1.0, 1):.3f}"])
    write("noise_gap.csv", ["group", "case", "y"], rows)


def timestamps():
    """Mixed date formats seen in real exports, one per row, plus junk."""
    vals = [
        "2025-08-23T16:00:00.000Z", "2025-08-23T16:00:00Z", "2025-08-23T16:00:00.123456Z",
        "2025-08-23T11:00:00-05:00", "2025-08-23 16:00", "2025-08-23", "2025/08/23",
        "8/23/2025", "8/23/2025 4:00 PM", "2025-08-23T16:00:00.123456789Z", "not a date", "2025",
    ]
    write("timestamps.csv", ["value"], [[v] for v in vals])


def main():
    rng = random.Random(2026)
    games_like(rng)
    rounds_like(rng)
    daily_series(rng)
    noise_gap(rng)
    timestamps()
    for p in sorted(HERE.glob("*.csv")):
        print(f"{p.name}: {p.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
