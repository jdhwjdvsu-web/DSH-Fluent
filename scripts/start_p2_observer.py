"""Opt-in dedicated P2 MCP using the existing observable upstream adapter."""
import argparse
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18010)
    args = parser.parse_args()
    # Never reuse, stop or take over an unknown listener.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", args.port))
    from dsh_fluent_worker.observable_mcp import main as existing_main
    existing_main(["--host", "127.0.0.1", "--port", str(args.port)])


if __name__ == "__main__":
    main()
