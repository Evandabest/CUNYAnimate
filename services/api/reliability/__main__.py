import sys

from . import calculate, records, runner

COMMANDS = {"run": runner.main, "calculate": calculate.main}


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "validate":
        rows = records.read(sys.argv[2])
        print(f"{len(rows)} rows valid")
        return 0
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("usage: python -m reliability {run|calculate|validate} ...", file=sys.stderr)
        return 2
    return COMMANDS[sys.argv[1]](sys.argv[2:])


sys.exit(main())
