#!/usr/bin/env python3
"""Dashboard server: static files + JSON API + WebSocket, standard library only.

    cd ~/dqn && python3 dashboard/server.py          ->  http://localhost:8000
"""
import argparse
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))          # so `import env` finds ~/dqn/env.py

from controller import Controller, ControllerError   # noqa: E402

STATIC = os.path.join(HERE, "static")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_BODY = 64 * 1024


# ---------------------------------------------------------------- websocket framing
def ws_frame(payload: bytes, opcode=0x1):
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload


async def ws_read(reader):
    """Return (opcode, payload) for one complete message; handles masking and fragmentation."""
    msg, op0 = b"", None
    while True:
        h = await reader.readexactly(2)
        fin, opcode, masked, n = h[0] & 0x80, h[0] & 0x0F, h[1] & 0x80, h[1] & 0x7F
        if n == 126:
            n = struct.unpack(">H", await reader.readexactly(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", await reader.readexactly(8))[0]
        if n > MAX_BODY:
            raise ValueError("frame too large")
        mask = await reader.readexactly(4) if masked else b""
        data = await reader.readexactly(n)
        if masked:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        if opcode >= 0x8:                                   # control frame
            return opcode, data
        op0 = opcode if opcode else op0
        msg += data
        if fin:
            return op0, msg


class Server:
    def __init__(self, ctl, host, port):
        self.ctl, self.host, self.port = ctl, host, port
        self.clients = set()

    # ---------------------------------------------------------------- broadcast
    async def broadcast(self, obj):
        data = ws_frame(json.dumps(obj).encode())
        for w in list(self.clients):
            try:
                w.write(data)
                await asyncio.wait_for(w.drain(), 1.0)
            except Exception:
                self.clients.discard(w)

    async def loop(self):
        last_state = 0.0
        while True:
            now = time.time()
            try:
                self.ctl.tick(now)
            except Exception as exc:                       # never let one bad tick kill the dashboard
                self.ctl.event("error", f"Internal error in controller tick: {exc!r}", "system")
            for ev in self.ctl.drain_events():
                await self.broadcast(dict(type="event", event=ev))
            if now - last_state >= 0.2:
                last_state = now
                await self.broadcast(self.ctl.snapshot(now))
            await asyncio.sleep(0.05)

    # ---------------------------------------------------------------- http
    async def handle(self, reader, writer):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        except Exception:
            writer.close()
            return
        try:
            lines = head.decode("latin-1").split("\r\n")
            method, target, _ = lines[0].split(" ", 2)
            hdr = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    hdr[k.strip().lower()] = v.strip()
            path = target.split("?", 1)[0]
            if path == "/ws" and hdr.get("upgrade", "").lower() == "websocket":
                await self.websocket(reader, writer, hdr)
                return
            body = b""
            if method == "POST":
                n = int(hdr.get("content-length", "0") or 0)
                if n > MAX_BODY:
                    return await self.respond(writer, 413, {"error": "body too large"})
                body = await reader.readexactly(n) if n else b""
            await self.route(writer, method, path, hdr, body)
        except Exception as exc:
            try:
                await self.respond(writer, 500, {"error": f"server error: {exc!r}"})
            except Exception:
                pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def respond(self, writer, code, obj=None, raw=None, ctype="application/json"):
        body = raw if raw is not None else json.dumps(obj).encode()
        reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 409: "Conflict",
                  413: "Payload Too Large", 500: "Internal Server Error"}.get(code, "OK")
        writer.write((f"HTTP/1.1 {code} {reason}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                      f"Cache-Control: no-store\r\nConnection: close\r\n\r\n").encode() + body)
        await writer.drain()

    async def route(self, writer, method, path, hdr, body):
        if method == "GET" and path == "/api/state":
            return await self.respond(writer, 200, self.ctl.snapshot())
        if method == "POST" and path.startswith("/api/"):
            if "application/json" not in hdr.get("content-type", ""):
                return await self.respond(writer, 400, {"error": "Content-Type must be application/json"})
            if not self.same_origin(hdr):
                return await self.respond(writer, 403, {"error": "cross-origin request refused"})
            try:
                data = json.loads(body or b"{}")
                if not isinstance(data, dict):
                    raise ValueError
            except ValueError:
                return await self.respond(writer, 400, {"error": "invalid JSON"})
            try:
                result = self.api(path, data)
            except ControllerError as exc:
                return await self.respond(writer, 409, {"error": str(exc)})
            except (KeyError, ValueError, TypeError) as exc:
                return await self.respond(writer, 400, {"error": f"bad request: {exc}"})
            return await self.respond(writer, 200, {"ok": True, **(result or {})})
        if method == "GET" and path == "/favicon.ico":
            return await self.respond(writer, 200, raw=b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#101a31"/><path d="M8 24 16 8l8 16" fill="none" stroke="#22d3ee" stroke-width="3"/></svg>', ctype="image/svg+xml")
        if method == "GET":
            return await self.static(writer, path)
        await self.respond(writer, 404, {"error": "not found"})

    def api(self, path, d):
        c = self.ctl
        if path == "/api/start":
            c.start(d.get("mode", "demo"))
        elif path == "/api/stop":
            c.stop("Simulation stopped by user")
        elif path == "/api/reset":
            c.reset()
        elif path == "/api/policy":
            c.set_policy(d["name"])
        elif path == "/api/config":
            c.update_config(d)
        elif path == "/api/car/zero":
            c.zero_car()
        elif path == "/api/led/manual-mode":
            c.led_manual_mode(bool(d["enabled"]))
        elif path == "/api/led/manual":
            c.led_manual(int(d["bs"]), str(d["state"]))
        else:
            raise ValueError("unknown endpoint")
        return {}

    @staticmethod
    def same_origin(hdr):
        origin = hdr.get("origin")
        if not origin:
            return True                                    # non-browser clients (curl, tests)
        host = hdr.get("host", "")
        return origin.split("://", 1)[-1] == host

    async def static(self, writer, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        full = os.path.realpath(os.path.join(STATIC, rel))
        if not full.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(full):
            return await self.respond(writer, 404, {"error": "not found"})
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            await self.respond(writer, 200, raw=f.read(), ctype=ctype)

    # ---------------------------------------------------------------- websocket
    async def websocket(self, reader, writer, hdr):
        if not self.same_origin(hdr) or "sec-websocket-key" not in hdr:
            return await self.respond(writer, 403, {"error": "refused"})
        acc = base64.b64encode(hashlib.sha1((hdr["sec-websocket-key"] + WS_GUID).encode()).digest()).decode()
        writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
        writer.write(ws_frame(json.dumps(self.ctl.hello()).encode()))
        writer.write(ws_frame(json.dumps(self.ctl.snapshot()).encode()))
        await writer.drain()
        self.clients.add(writer)
        try:
            while True:
                opcode, data = await ws_read(reader)
                if opcode == 0x8:
                    break
                if opcode == 0x9:                          # ping -> pong
                    writer.write(ws_frame(data, 0xA))
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            self.clients.discard(writer)

    async def run(self):
        srv = await asyncio.start_server(self.handle, self.host, self.port)
        self.ctl.start_workers()
        print(f"Dashboard running at http://{self.host}:{self.port}  (Ctrl+C to stop)")
        async with srv:
            await asyncio.gather(srv.serve_forever(), self.loop())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    ctl = Controller()
    try:
        asyncio.run(Server(ctl, a.host, a.port).run())
    except KeyboardInterrupt:
        pass
    finally:
        for led_state in ("off",):
            ctl.leds.set_auto(["off"] * 3)
        ctl.shutdown()


if __name__ == "__main__":
    main()
