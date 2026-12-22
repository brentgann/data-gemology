#!/usr/bin/env python3
"""Synthetic fixtures for the read-the-rough and look-for-inclusions tests.

Every file is generated, deterministic (seeded), and small. No real rows.
The tests call these builders into a temporary directory at test time, so
nothing here is committed as CSV.

    python3 -I tests/fixtures/make_inclusions_fixtures.py OUTDIR   # write them all, to look at
    python3 -I tests/fixtures/make_inclusions_fixtures.py OUTDIR --wide   # also the 113k x 40 timing file
"""

import csv
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path


def _write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


# ---------------------------------------------------------------- read-the-rough

def sales(d):
    """Store-day sales: key date + store_id, store_id -> region, 0-1 discount, boolean promo.
    Dates are M/D/YYYY in Jan to Dec with days 1 to 12, so every one also reads day-first."""
    rnd = random.Random(1)
    stores = {f"S{i:02d}": ["North", "South", "West"][i % 3] for i in range(12)}
    rows = []
    for m in range(1, 13):
        for day in range(1, 13):
            for s, region in stores.items():
                units = rnd.randint(5, 60)
                rows.append([f"{m}/{day}/2026", s, region, units, f"{units * 9.5:.2f}",
                             f"{rnd.choice([0, 0.05, 0.1, 0.15]):.2f}", rnd.choice(["true", "false"])])
    return _write(Path(d) / "sales.csv",
                  ["date", "store_id", "region", "units", "revenue_usd", "discount_pct", "is_promo"], rows)


def iso_ms(d):
    """Millisecond ISO timestamps with Z, the shape most APIs export."""
    rows = []
    t = datetime(2025, 8, 23, 16, 0, 0)
    for i in range(40):
        rows.append([(t + timedelta(days=i, hours=i % 5)).strftime("%Y-%m-%dT%H:%M:%S.000Z"), i])
    return _write(Path(d) / "iso_ms.csv", ["startDate", "v"], rows)


def big_ids(d):
    """Nine-digit game IDs that %g would print as 4.00869e+08."""
    rows = [[400868876 + i * 977, 2000 + i % 7, i % 3] for i in range(300)]
    return _write(Path(d) / "big_ids.csv", ["id", "homeId", "flag"], rows)


def rounds3(d, dupes=0):
    """Event x round x player grain: no single column or pair is unique.
    Also a near-unique 'scores' string, a 2-value 'wx_source', and a timestamp
    'card_updated_utc', none of which should determine anything."""
    rnd = random.Random(3)
    players = [f"Player {i:03d}" for i in range(60)]
    rows = []
    for e in range(20):
        event = 50000 + e * 13
        field = rnd.sample(players, 35)
        for r in (1, 2, 3):
            for p in field:
                stamp = datetime(2024, 1, 1) + timedelta(days=e * 7 + r, minutes=rnd.randint(0, 900))
                holes = [rnd.randint(3, 4) for _ in range(18)]
                rows.append([event, r, p, "/".join(map(str, holes)), sum(holes),
                             rnd.choice(["archive", "forecast"]), stamp.strftime("%Y-%m-%dT%H:%M:%S")])
    for i in range(dupes):
        rows.append(list(rows[i * 7]))
    return _write(Path(d) / ("rounds3_dupes.csv" if dupes else "rounds3.csv"),
                  ["event", "round", "player", "scores", "total", "wx_source", "card_updated_utc"], rows)


def lopsided(d):
    """A date column with many rows per date and a child label that's 97% one value.
    Every date happens to map to one label, but only because the label barely varies."""
    rnd = random.Random(4)
    rows = []
    for i in range(60):
        dt = (date(2024, 9, 1) + timedelta(days=i)).isoformat()
        cls = "fcs" if i in (5, 40) else "fbs"
        for g in range(12):
            rows.append([dt, f"T{rnd.randint(0, 200)}", cls, rnd.randint(0, 50)])
    return _write(Path(d) / "lopsided.csv", ["gameDate", "team", "classification", "points"], rows)


def wide(d, n_rows=500, n_cols=45):
    """Many low-cardinality label columns, to exercise the key-search cap."""
    rnd = random.Random(5)
    header = [f"c{i:02d}" for i in range(n_cols)]
    rows = [[f"v{rnd.randint(0, 9)}" for _ in range(n_cols)] for _ in range(n_rows)]
    return _write(Path(d) / "wide.csv", header, rows)


# ---------------------------------------------------------------- look-for-inclusions

def orders(d):
    """The v1.0 dirty file: every classic inclusion once."""
    rnd = random.Random(6)
    states = ["New York"] * 20 + ["NY", "ny ", "new york"] + ["Ohio"] * 20
    rows = []
    for i in range(240):
        day = date(2026, 1, 1) + timedelta(days=i)
        qty = rnd.randint(1, 9)
        price = f"{rnd.uniform(5, 40):.2f}"
        weight = f"{rnd.randint(1, 9)}kg"
        coupon = "" if day.month == 3 else rnd.choice(["A", "B", "C"])
        rows.append([f"O{i:04d}", day.isoformat(), rnd.choice(states), "Sao Paulo", qty, price,
                     f"{rnd.uniform(0, 0.4):.2f}", weight, coupon, f"C{rnd.randint(1, 30):03d}"])
    rows[0][0] = rows[1][0] = "O0000"  # duplicate key
    rows[3][0] = rows[2][0] = "O0002"
    rows[10][4] = -3  # negative quantity
    rows[11][6] = "1.70"  # percentage out of range
    rows[12][1] = "2031-05-01"  # future
    rows[13][1] = "1900-01-01"  # sentinel
    rows[14][1] = "03/04/2026"  # second date format
    rows[15][3] = "SÃ£o Paulo"  # encoding junk
    rows[16][5] = "N/A"  # placeholder
    rows[17][7] = "2lb"  # mixed units
    rows[18][9] = "C999"  # missing in ref
    for j in (20, 21, 22, 23):
        rows[j][5] = "125000.00"  # scale jump, 10,000x the median
    rows.append(list(rows[30]))  # exact duplicate row
    _write(Path(d) / "customers.csv", ["id", "name"], [[f"C{i:03d}", f"Customer {i}"] for i in range(1, 31)])
    return _write(Path(d) / "orders.csv", ["order_id", "order_date", "state", "city", "qty", "price",
                                           "margin_pct", "weight", "coupon", "customer_id"], rows)


def clean(d):
    rnd = random.Random(7)
    rows = [[f"K{i:04d}", (date(2025, 1, 1) + timedelta(days=i)).isoformat(), rnd.choice(["red", "blue", "green"]),
             rnd.randint(1, 20), f"{rnd.uniform(10, 20):.2f}"] for i in range(200)]
    return _write(Path(d) / "clean.csv", ["key", "day", "color", "units", "amount"], rows)


def games(d, n_teams=260):
    """Football-shaped schedule: millisecond timestamps, scheduled future games,
    a provider column with 'DraftKings'/'Draft Kings', a team column past 200
    distinct values with 'Hardin Simmons'/'Hardin-Simmons', big IDs, attendance
    blank in one month, and quarter strings that differ only by '/' placement."""
    rnd = random.Random(8)
    teams = [f"College {i:03d}" for i in range(n_teams)] + ["Hardin Simmons", "Hardin-Simmons", "DePauw", "Depauw"]
    rows = []
    start = datetime(2026, 9, 5, 16, 0, 0)
    for i in range(1200):
        t = start + timedelta(days=i // 10, hours=i % 6)
        future = t.date() > date(2026, 12, 18)
        home, away = rnd.sample(teams, 2)
        hp = "" if future else rnd.randint(0, 60)
        ap = "" if future else rnd.randint(0, 60)
        att = "" if (future or t.month == 10) else rnd.randint(8000, 90000)
        q = "" if future else rnd.choice(["3/10/0/0", "31/0/0/0", "7/3/3/7", "7/3/-3/7", "14/7/0/0"])
        prov = rnd.choice(["DraftKings"] * 8 + ["Draft Kings", "ESPN Bet", "Bovada"])
        rows.append([400868876 + i * 991, 2026, t.strftime("%Y-%m-%dT%H:%M:%S.000Z"), 0 if future else 1,
                     home, away, hp, ap, att, q, prov])
    return _write(Path(d) / "games.csv", ["id", "season", "startDate", "completed", "homeTeam", "awayTeam",
                                          "homePoints", "awayPoints", "attendance", "homeQuarters", "provider"], rows)


def typo_future(d):
    """A future date with no schedule signal: should stay a high finding."""
    rows = [[f"R{i:03d}", (date(2025, 3, 1) + timedelta(days=i)).isoformat(), i % 7 + 1] for i in range(100)]
    rows[50][1] = "2027-03-01"
    return _write(Path(d) / "typo_future.csv", ["rid", "day", "qty"], rows)


def pdga_like(d):
    """Disc-golf rounds: zero course lengths, one 187 round, a rating column whose
    blanks fall from 50% to 7% over the years, a name with two member numbers,
    a name spelled two ways for one number, and a history starting in 2019."""
    rnd = random.Random(9)
    players = {f"Player {i:02d}": 10000 + i for i in range(40)}
    rows = []
    blank_share = {2020: 0.5, 2021: 0.43, 2022: 0.35, 2023: 0.28, 2024: 0.2, 2025: 0.13, 2026: 0.07}
    for y, share in blank_share.items():
        for k in range(60):
            dt = date(y, 3, 1) + timedelta(days=k * 4)
            name = rnd.choice(list(players))
            total = rnd.randint(50, 68)
            rating = "" if rnd.random() < share else rnd.randint(850, 1000)
            rows.append([dt.isoformat(), 70000 + y * 10 + k % 5, k % 3 + 1, name, players[name],
                         rnd.randint(5200, 7400), total, total - 54, rating])
    for j in range(5):
        rows[j * 37][5] = 0  # zero course length
    rows[100][6], rows[100][7] = 187, 133  # far outlier
    rows[200][4] = 99999  # Player xx gets a second member number
    rows.append(rows[300][:3] + ["player 03 ", players["Player 03"]] + rows[300][5:])  # same number, second spelling
    return _write(Path(d) / "pdga_like.csv", ["date", "event", "round", "player", "pdga", "length", "total",
                                              "to_par", "rating_now"], rows)


def long_history(d):
    """Dates that really start in 1869 and run on: not a 1900 default."""
    rows = []
    for y in range(1869, 1960):
        for k in range(3):
            rows.append([f"{y}-11-{k + 1:02d}", f"Team {k}", k])
    return _write(Path(d) / "long_history.csv", ["gameDate", "team", "points"], rows)


def wide_timing(d, n_rows=113000, n_cols=40):
    """113,000 x 40 mixed-role file for the runtime check."""
    rnd = random.Random(10)
    header = ["id", "season", "week", "startDate", "completed"]
    header += [f"team_{i}" for i in range(5)] + [f"cat_{i}" for i in range(10)]
    header += [f"num_{i}" for i in range(15)] + [f"elo_{i}" for i in range(5)]
    header = header[:n_cols]
    teams = [f"Team {i}" for i in range(1700)]
    t0 = datetime(1990, 1, 1)
    path = Path(d) / "wide_timing.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for i in range(n_rows):
            t = t0 + timedelta(minutes=i * 300)
            r = [400000000 + i, t.year, (t.timetuple().tm_yday // 7) + 1, t.strftime("%Y-%m-%dT%H:%M:%S.000Z"), rnd.randint(0, 1)]
            r += [rnd.choice(teams) for _ in range(5)] + [f"c{rnd.randint(0, 30)}" for _ in range(10)]
            r += [rnd.randint(0, 80) if rnd.random() > 0.1 else "" for _ in range(15)]
            r += [f"{rnd.gauss(1500, 200):.1f}" if rnd.random() > 0.3 else "" for _ in range(5)]
            w.writerow(r[:n_cols])
    return path


ALL = [sales, iso_ms, big_ids, rounds3, lopsided, wide, orders, clean, games, typo_future, pdga_like, long_history]

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for fn in ALL:
        print(fn(out))
    print(rounds3(out, dupes=3))
    if "--wide" in sys.argv:
        print(wide_timing(out))
