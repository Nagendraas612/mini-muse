"""Minimal forward proxy that only reaches public addresses on ports 80 and 443."""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

PORTS = {80, 443}


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def resolve_public(host: str, port: int) -> str:
    if port not in PORTS:
        raise PermissionError(f"port {port} is not allowed")
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = [info[4][0] for info in infos]
    if not addresses or not all(is_public(a) for a in addresses):
        raise PermissionError(f"{host} is not a public address")
    # Prefer IPv4, and connect to the checked IP so DNS cannot change underneath us.
    return next((a for a in addresses if ":" not in a), addresses[0])


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await asyncio.wait_for(reader.read(65536), timeout=120):
            writer.write(data)
            await writer.drain()
    except (OSError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=30)
        request, *headers = head.decode("latin-1").split("\r\n")
        method, target, version = request.split(" ", 2)
        if method == "CONNECT":
            parts = urlsplit("//" + target)
            port = parts.port or 443
        else:
            parts = urlsplit(target)
            if parts.scheme != "http":
                raise PermissionError("unsupported scheme")
            port = parts.port or 80
        address = await resolve_public(parts.hostname or "", port)
        up_reader, up_writer = await asyncio.wait_for(asyncio.open_connection(address, port), timeout=15)
        if method == "CONNECT":
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        else:
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            kept = [h for h in headers if h and not h.lower().startswith(("proxy-", "connection:", "host:"))]
            lines = [f"{method} {path} {version}", f"Host: {parts.netloc}", *kept, "Connection: close"]
            up_writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        await asyncio.gather(pipe(reader, up_writer), pipe(up_reader, writer))
    except PermissionError as error:
        print(f"blocked: {error}")
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    except Exception as error:
        print(f"failed: {type(error).__name__}")
        writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    finally:
        writer.close()


async def main() -> None:
    server = await asyncio.start_server(handle, "0.0.0.0", 3128, limit=65536)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
