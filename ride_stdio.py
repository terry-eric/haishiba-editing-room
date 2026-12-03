"""Run a single Ride Editor operation over the MCP stdio transport."""
import asyncio
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def call(tool, args):
    server = Path(__file__).with_name('mcp_server.py')
    params = StdioServerParameters(command=sys.executable, args=['-X', 'utf8', str(server)])
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            result = await session.call_tool(tool, args)
    if result.is_error:
        raise ValueError(' '.join(item.text for item in result.content if hasattr(item, 'text')))
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


if __name__ == '__main__':
    try:
        print(json.dumps(asyncio.run(call(sys.argv[1], json.load(sys.stdin)))))
    except Exception as exc:
        sys.exit(str(exc))
