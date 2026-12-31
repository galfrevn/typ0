"""Shared engineering allowance for this Alpha campaign. Amounts are nanodollars."""

import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

USD = 10**9
CAP = 200 * USD
DEVELOPMENT = 150 * USD


def location():
    common = subprocess.check_output(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], text=True
    ).strip()
    return Path(common) / "alpha-spend-v1.sqlite"


def initialize(path):
    # Exclusive creation is a one-time operator action, never automatic recovery.
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with closing(connect(path)) as db, db:
        db.execute("""CREATE TABLE requests (
            id TEXT PRIMARY KEY NOT NULL,
            phase TEXT NOT NULL CHECK(phase IN ('development','validation')),
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            ceiling INTEGER NOT NULL CHECK(ceiling > 0),
            charged INTEGER CHECK(charged >= 0),
            receipt TEXT UNIQUE,
            created TEXT DEFAULT CURRENT_TIMESTAMP,
            CHECK ((charged IS NULL) = (receipt IS NULL))
        )""")


def connect(path):
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=15)
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA fullfsync=ON")
    return db


def totals(db):
    return db.execute("""SELECT coalesce(sum(charged),0),
        coalesce(sum(CASE WHEN charged IS NULL THEN ceiling END),0),
        coalesce(sum(CASE WHEN phase='development' THEN coalesce(charged,ceiling) END),0),
        count(CASE WHEN charged>ceiling THEN 1 END) FROM requests""").fetchone()


def identifier(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", value)


def reserve(db, request, phase, provider, model, ceiling):
    if phase not in ("development", "validation") or not all(map(identifier, (request, provider, model))):
        raise ValueError("Invalid request identity")
    if type(ceiling) is not int or not 0 < ceiling <= CAP:
        raise ValueError("Missing or invalid price bound")
    with db:
        db.execute("BEGIN IMMEDIATE")
        spent, held, development, over = totals(db)
        if over or spent + held + ceiling > CAP:
            raise PermissionError("Campaign budget unavailable")
        if phase == "development" and development + ceiling > DEVELOPMENT:
            raise PermissionError("Final validation reserve protected")
        db.execute("""INSERT INTO requests (id,phase,provider,model,ceiling)
                      VALUES (?,?,?,?,?)""", (request, phase, provider, model, ceiling))


def settle(db, request, receipt, charged):
    if not identifier(request) or type(charged) is not int or charged < 0 or not identifier(receipt):
        raise ValueError("Unconfirmed charge")
    with db:
        changed = db.execute("""UPDATE requests SET receipt=?, charged=?
                                WHERE id=? AND charged IS NULL""", (receipt, charged, request))
        if changed.rowcount != 1:
            raise ValueError("Missing or already settled request")
    if totals(db)[3]:
        raise RuntimeError("Price ceiling violated. Suspend all spending.")


if __name__ == "__main__":
    path = location()
    if sys.argv[1:] == ["init"]:
        initialize(path)
    elif sys.argv[1:]:
        sys.exit("Usage: spend.py [init]")
    with closing(connect(path)) as db:
        spent, held, development, over = totals(db)
        for key, value in (("spent", spent), ("held", held), ("available", CAP - spent - held),
                           ("development", min(DEVELOPMENT - development, CAP - spent - held))):
            print(f"{key} USD {value / USD:.9f}")
        if over:
            sys.exit("Suspended due to a price violation")
