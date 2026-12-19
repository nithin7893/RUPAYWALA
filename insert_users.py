"""Disabled legacy script.

The original ``insert_users.py`` deleted every row in ``users`` and then inserted
three accounts with hard-coded passwords, using a hard-coded database password
and bypassing the application's model/session infrastructure. That is unsafe in
every environment and is no longer supported.

Use one of these instead:

* ``bootstrap_admin.py`` to create the first administrator explicitly; or
* ``seed_users.py`` for development-only demo accounts (requires
  ``SEED_DEV_PASSWORD`` and ``--yes``); or
* the admin panel (``/admin/users``) to manage roles through the reviewed API.

This stub intentionally performs no database connection, no deletion, no
schema creation and contains no credentials.
"""

from __future__ import annotations

import sys


def main() -> int:
    print(
        "insert_users.py is disabled: it used to delete all users and insert "
        "hard-coded credentials. Use bootstrap_admin.py for an explicit admin "
        "bootstrap, or the admin panel for role changes.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
