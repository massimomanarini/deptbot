"""Command line: `deptbot validate CONFIG...`.

Runs the same checks as the loader (ADR 0006): strict keys, registered
handlers and components, handler options, unique ids, exit phrases for
sticky departments. Exit status 1 if any file fails.
"""

from __future__ import annotations

import argparse
import sys

from .config import ConfigError, load_tenant


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="deptbot")
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="validate tenant YAML files")
    validate.add_argument("configs", nargs="+", metavar="CONFIG")
    args = parser.parse_args(argv)

    failed = 0
    for path in args.configs:
        try:
            config = load_tenant(path)
        except ConfigError as e:
            failed += 1
            print(f"ERROR {e}")
        else:
            print(f"OK    {path} (tenant {config.tenant!r}, "
                  f"{len(config.departments)} departments)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
