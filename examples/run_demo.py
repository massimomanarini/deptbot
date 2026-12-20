"""Interactive demo: run with `python -m examples.run_demo` from the repo root."""

from deptbot import bootstrap, load_tenant, Session


def main() -> None:
    import os, sys

    path = sys.argv[1] if len(sys.argv) > 1 else "configs/demo.yaml"
    cfg = load_tenant(os.path.join(os.path.dirname(__file__), "..", path))
    orch = bootstrap(cfg)
    session = Session(session_id="demo-1", tenant=cfg.tenant)

    print(f"Bot: {cfg.welcome}\n")
    while True:
        try:
            text = input("Tu:  ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        print(f"Bot: {orch.handle(text, session)}\n")
        print(f"[stato: reparto={session.department} sticky={session.sticky} "
              f"core_data={session.core_data}]\n")


if __name__ == "__main__":
    main()
