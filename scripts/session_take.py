"""Run the eight-bar workflow over the background MCP stdio connection."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client


async def run(args):
    project = args.project.expanduser().resolve()
    profile = json.loads(args.profile.read_text())
    transport = StdioServerParameters(
        command=sys.executable, args=["-m", "logic_mcp.cli"]
    )
    async with stdio_client(transport) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def tool(name, **kwargs):
            result = await client.call_tool(name, kwargs, read_timeout_seconds=150.0)
            if result.is_error:
                raise RuntimeError(result.content[0].text)
            return json.loads(result.content[0].text)

        if args.template:
            prepared = await tool(
                "session_prepare",
                template=str(args.template.resolve()),
                destination=str(project),
                chords=args.chords,
                request_open=args.request_open,
            )
            print(prepared, flush=True)
            if prepared.get("state") != "opened":
                print(
                    "Open the prepared copy once, leave Logic in the background and run again without --template."
                )
                return
            await asyncio.sleep(6)
        title = project.name + " - Tracks"
        snapshot = await tool("background_snapshot")
        if snapshot["project"] != title:
            raise ValueError("Open the specified project")
        state = dict(project_title=title, chords=args.chords, profile=profile)
        ticket = args.output.with_suffix(".take.json")
        if args.output.exists():
            raise FileExistsError(args.output)
        if args.resume:
            previous = json.loads(ticket.read_text())
            if previous["state"] != state:
                raise ValueError("Resume with the original settings")
            before = previous["before"]
        else:
            if ticket.exists():
                raise FileExistsError(
                    f"{ticket} already exists. Use --resume or a new output name."
                )
            generated = await tool("session_generate", **state)
            if generated["state"] != "pending_snapshot":
                raise RuntimeError(generated)
            before = generated["before"]
            with ticket.open("x") as f:
                json.dump(dict(state=state, before=before), f, indent=2)
        deadline = time.monotonic() + 180
        while True:
            result = await tool(
                "session_export",
                **state,
                before=before,
                output_dir=str(args.output.resolve()),
                capture_logic_audio=args.wav,
                wait_seconds=8,
            )
            print(result, flush=True)
            if result["state"] == "confirmed":
                return
            if result["state"] != "pending_snapshot":
                raise RuntimeError(result)
            if time.monotonic() > deadline:
                raise TimeoutError(
                    "No current autosave; retry with --resume when Logic has saved."
                )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--template", type=Path)
    p.add_argument("--chords", nargs=8, required=True)
    p.add_argument(
        "--profile",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "examples/session.json",
    )
    p.add_argument(
        "--wav",
        action="store_true",
        help="Play the cycle audibly and capture Logic audio",
    )
    p.add_argument(
        "--request-open",
        action="store_true",
        help="Ask macOS to open the copy in background. Application alerts may take focus.",
    )
    p.add_argument("--resume", action="store_true")
    args = p.parse_args()
    if args.request_open and not args.template:
        p.error("--request-open requires --template")
    asyncio.run(run(args))
