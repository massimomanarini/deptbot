"""Command line: `deptbot validate`, `check`, `serve` and `review`.

`check CONFIG` asks the real model one question and says whether it answered.
`--llm` and `--model` (check, serve) try another provider without editing the
file.

`review CONFIG` opens the conversations kept by review mode (ADR 0011) as a page
on this computer; `--delete` erases them.

`validate` runs the same checks as the loader (ADR 0006): strict keys, registered
handlers and components, handler options, unique ids, exit phrases for
sticky departments. Exit status 1 if any file fails.
"""

from __future__ import annotations

import argparse
import sys
import time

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
    serve.add_argument("--trusted-proxies", metavar="IP[,IP...]",
                       help="addresses or networks of the reverse proxy in front of "
                            "the bot, whose X-Forwarded-For gives the visitor's IP "
                            "(default: this machine only)")
    serve.add_argument("--review", action="store_true",
                       help="keep the conversations for review, as `review: enabled: "
                            "true` in the config")
    review = commands.add_parser("review", help="read the conversations kept for review")
    review.add_argument("config", metavar="CONFIG")
    review.add_argument("--no-open", action="store_true", help="do not open the browser")
    review.add_argument("--delete", metavar="ID", help="delete one conversation by its "
                        "code, or `tutte` for all of them, instead of reading")
    check = commands.add_parser("check", help="ask the model one question, to see "
                                              "if key, model and network work")
    check.add_argument("config", metavar="CONFIG")
    for command in (serve, check):
        command.add_argument("--llm", metavar="NAME", help="use this LLM instead of the "
                             "config's (claude, openai_compatible, default)")
        command.add_argument("--model", help="use this model instead of the config's")
    args = parser.parse_args(argv)

    if args.command == "check":
        return _check(args)

    if args.command == "review":
        return _review(args)

    if args.command == "serve":
        try:
            from .server import serve as run
        except ImportError:
            print('The gateway needs the server extra: pip install "deptbot[server]"')
            return 1
        try:
            configs = [load_tenant(c, llm=args.llm, model=args.model) for c in args.configs]
            if args.review:
                for config in configs:
                    config.review.enabled = True
            run(configs, args.host, args.port, demo=args.demo,
                trusted_proxies=args.trusted_proxies)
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


def _review(args: argparse.Namespace) -> int:
    import webbrowser

    from .review import delete, purge
    from .review_page import write_page

    try:
        config = load_tenant(args.config)
        purge(config)
        if args.delete:
            everything = args.delete == "tutte"
            count = delete(config.tenant, None if everything else args.delete)
            print(f"Conversazioni cancellate: {count}")
            return 0 if count or everything else 1
        path, count = write_page(config)
    except (ConfigError, OSError) as e:
        print(f"ERRORE {e}")
        return 1
    print(f"Conversazioni salvate: {count}\nPagina: {path}")
    if not args.no_open:
        webbrowser.open(path.as_uri())
    return 0


def _check(args: argparse.Namespace) -> int:
    """One real call: the triage of the tenant's first example question."""
    from . import bootstrap
    from .ports import LLMError
    from .session import Session

    try:
        config = load_tenant(args.config, llm=args.llm, model=args.model)
        bot = bootstrap(config)
    except ConfigError as e:
        print(f"ERRORE {e}")
        return 1
    llm = config.components.get("llm", "default")
    if llm == "default":
        print("ATTENZIONE: questa configurazione usa il modello finto, non chiama "
              "nessun servizio. Aggiungi per esempio: --llm claude")
        return 1
    name = f"{llm} ({config.llm_options.get('model', '?')})"
    question = next((e for d in config.departments for e in d.examples), "Ciao")
    session = Session("check", config.tenant)
    session.add("user", question)
    started = time.monotonic()
    try:
        decision = bot._classify(session)
    except LLMError as e:
        print(f"ERRORE {name} non ha risposto: {e}")
        return 1
    print(f"OK {name} ha risposto in {time.monotonic() - started:.1f} secondi.\n"
          f"   Domanda: {question}\n"
          f"   Reparto scelto: {decision.department or 'nessuno'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
