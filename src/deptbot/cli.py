"""Command line: `deptbot validate CONFIG...` and `deptbot serve CONFIG...`.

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
    serve = commands.add_parser("serve", help="run the HTTP gateway (deptbot[server])")
    serve.add_argument("configs", nargs="+", metavar="CONFIG")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--demo", action="store_true",
                       help="also serve a test page with the widget at /demo/TENANT")
    args = parser.parse_args(argv)

    if args.command == "serve":
        try:
            from .server import serve as run
        except ImportError:
            print('The gateway needs the server extra: pip install "deptbot[server]"')
            return 1
        try:
            run(args.configs, args.host, args.port, demo=args.demo)
        except ConfigError as e:
            print(f"ERROR {e}")
            return 1
        return 0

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
