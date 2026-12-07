"""CLI para arrancar el servidor MCP de CE3X v3.2 en modo `stdio` o `streamable-http`."""

from __future__ import annotations

import argparse
import os
import sys

from mcp_servers.ce3x_server.server import create_ce3x_mcp_server


def main() -> int:
    parser = argparse.ArgumentParser(description="Servidor MCP CE3X v3.2 (ce3x-calc-server)")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=os.getenv("CE3X_MCP_TRANSPORT", "stdio"),
        help="Transporte MCP: stdio (por defecto) o streamable-http.",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("CE3X_MCP_HOST", "127.0.0.1"),
        help="Host para streamable-http (por defecto 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("CE3X_MCP_PORT", "8001")),
        help="Puerto para streamable-http (por defecto 8001).",
    )
    parser.add_argument(
        "--path",
        default="/mcp",
        help="Ruta HTTP para streamable-http (por defecto /mcp).",
    )
    args = parser.parse_args()

    server = create_ce3x_mcp_server()
    if args.transport == "stdio":
        server.run(transport="stdio")
    else:
        server.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            streamable_http_path=args.path,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
