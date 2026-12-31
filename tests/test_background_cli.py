"""Exercise the installed aliases without controlling a running DAW."""
import asyncio
from pathlib import Path
import sys

import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client


@pytest.mark.skipif(sys.platform != "darwin", reason="background control uses macOS AX")
@pytest.mark.parametrize("name", ["logic-pro-mcp", "logic-mcp"])
def test_background_default(name):
    async def check():
        command = Path(sys.executable).parent / name
        params = StdioServerParameters(command=str(command), env={"LOGIC_MCP_INSPECT_ONLY": "0"})
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            init = await client.initialize()
            assert "background_snapshot" in init.instructions
            assert {t.name for t in (await client.list_tools()).tools} == {
                "inspect_midi", "edit_midi", "bounce_midi", "open_midi", "capture_mix",
                "background_parameter", "background_timeline", "background_transport", "background_track", "background_region", "background_plugin",
                "studio_patch", "studio_route_region", "studio_render_midi", "verify_render", "studio_region", "studio_import", "studio_project", "studio_channel",
                "background_go_to_beginning", "background_open_mastering",
                "background_snapshot", "background_set", "background_master_step",
                "session_prepare", "session_player", "session_generate", "session_export",
                "arrangement_marker", "arrangement_edit", "arrangement_remove",
            }
            assert not (await client.list_resources()).resources
    asyncio.run(check())
