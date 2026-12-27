"""Recast: find revenue growth rates that divide two versions of the same company."""

import sqlite3
import sys

if sqlite3.sqlite_version_info < (3, 25):
    sys.exit(f"SQLite >= 3.25 required, found {sqlite3.sqlite_version}")
