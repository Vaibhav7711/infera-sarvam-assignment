"""Container health probes without curl or shell dependencies."""

import asyncio
import sys
import urllib.request

from .mcp_gateway import MCPGateway


async def mcp_ready():
    async with MCPGateway("http://127.0.0.1:8001/mcp", timeout=3) as gateway:
        return bool(gateway.tools)


def main():
    try:
        if sys.argv[1:] == ["mcp"]:
            healthy = asyncio.run(mcp_ready())
        elif sys.argv[1:] == ["chat"]:
            with urllib.request.urlopen("http://127.0.0.1:8000/api/ready", timeout=5) as response:
                healthy = response.status == 200
        else:
            healthy = False
    except Exception:
        healthy = False
    raise SystemExit(0 if healthy else 1)


if __name__ == "__main__":
    main()
