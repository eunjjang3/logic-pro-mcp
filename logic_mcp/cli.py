"""Launch the background server with per-call approval for studio UI actions."""
import argparse
import os
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description="Logic Pro MCP over stdio (background by default)")
    parser.add_argument("--full", action="store_true",
                        help="Allow foreground control, including activation, clicks and keyboard input")
    args = parser.parse_args()

    # Preserve the inert full-schema inspection path without loading macOS frameworks.
    if os.environ.get("LOGIC_MCP_INSPECT_ONLY") == "1" or args.full:
        from .server import main as run_full
        run_full()
        return
    if sys.platform != "darwin":
        parser.error("Logic Pro control requires macOS")
    from .background import mcp
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
