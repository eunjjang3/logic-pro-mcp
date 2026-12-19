"""Opt-in live MCP round trips. Use a disposable project, with Logic in the background."""
import argparse
import asyncio
import sys
import threading
from pathlib import Path

import AppKit as A
import Foundation as F
import objc
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import json

ids = {"com.apple.logic10", "com.apple.mobilelogic"}
activated = threading.Event()


async def probe(title, index, assistant):
    root = str(Path(__file__).resolve().parents[1])
    params = StdioServerParameters(command=sys.executable, args=["-m", "logic_mcp.background"],
                                  cwd=root, env={"PYTHONPATH": root})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(name="background_snapshot", **kwargs):
            result = await client.call_tool(name, kwargs)
            if result.is_error:
                raise RuntimeError(result.content[0].text)
            return json.loads(result.content[0].text)

        original = await call()
        if title != original["project"]:
            raise RuntimeError("Unexpected project")
        print("tracks", len(original["tracks"]), "regions", len(original["regions"]))

        async def check(name, control, read, old, new, track=None):
            if activated.is_set():
                raise RuntimeError("Logic became active")

            async def change(source, dest):
                args = dict(project_title=title, control=control, expected=source)
                if name == "background_set":
                    args.update(value=dest, track=track)
                else:
                    args.update(direction="up" if source == old else "down")
                return await call(name, **args)

            try:
                result = await change(old, new)
                current = read(await call())
                print(control, old, "->", current, result["state"])
                if current != new or result["state"] != "confirmed":
                    raise RuntimeError("Unexpected readback")
            finally:
                value = read(await call())
                if value == new:
                    await change(new, old)
                if read(await call()) != old:
                    raise RuntimeError(f"Check {control} manually, original was {old}")

        for key in ("volume", "pan", "cycle", "count_in", "tempo"):
            strip = index if key in ("pan", "volume") else None

            def read(d):
                row = next(t for t in d["tracks"] if t["index"] == strip) if strip else d["transport"]
                return float(row[key])

            old = read(original)
            new = 1-old if key in ("cycle", "count_in") else old-1
            await check("background_set", key, read, old, new, strip)
        if assistant:
            for key in ("Width", "Loudness", "Excite"):
                def read(d):
                    v = d["mastering"][key]
                    return ("on" if v else "off") if key == "Excite" else v
                old = read(original)
                if old not in ("0.00", "off"):
                    raise RuntimeError("Assistant test expects neutral settings")
                await check("background_master_step", key, read, old, "on" if key == "Excite" else "+0.01")
        if original != await call():
            raise RuntimeError("Final snapshot differs")
        print("Snapshot restored")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--test-project", required=True)
    p.add_argument("--track", type=int, default=1)
    p.add_argument("--assistant", action="store_true")
    args = p.parse_args()
    ws = A.NSWorkspace.sharedWorkspace()
    pb = A.NSPasteboard.generalPasteboard()
    count = pb.changeCount()
    errors = []

    def observe(note):
        if note.userInfo()["NSWorkspaceApplicationKey"].bundleIdentifier() in ids:
            activated.set()

    observer = ws.notificationCenter().addObserverForName_object_queue_usingBlock_(
        A.NSWorkspaceDidActivateApplicationNotification, None, None, observe)
    if ws.frontmostApplication().bundleIdentifier() in ids:
        raise RuntimeError("Logic must already be in the background")

    def run():
        try:
            asyncio.run(probe(args.test_project, args.track, args.assistant))
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=run)
    worker.start()
    samples = 0
    while worker.is_alive():
        with objc.autorelease_pool():
            if ws.frontmostApplication().bundleIdentifier() in ids:
                activated.set()
            samples += 1
            F.NSRunLoop.currentRunLoop().runUntilDate_(F.NSDate.dateWithTimeIntervalSinceNow_(.012))
    worker.join()
    ws.notificationCenter().removeObserver_(observer)
    print("Samples", samples, "Logic activated", activated.is_set(), "pasteboard delta", pb.changeCount()-count)
    if errors:
        raise errors[0]
    if activated.is_set():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
