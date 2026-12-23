"""The agent's side of the network: the media WebSocket and the nurse's screen, on 127.0.0.1 only.

What it is: a FastAPI app. `/media` takes one stream per phone leg and hands
it to whoever is waiting for that leg. `/nurse` shows the summary and
`/nurse/events` pushes every change to it.
Why it exists in a voice agent: the carrier calls you. Your code is a server
that must keep up with 50 messages a second for every call.
"""
from __future__ import annotations

import asyncio
import json
from typing import Awaitable, Callable

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, StreamingResponse

from p18_phoneagent import HOST, PACKAGE_DIR, wire
from p18_phoneagent.phoneline import PhoneLine


class Desk:
    """What the nurse sees. The last state is kept, so a page opened late is complete."""

    def __init__(self):
        self.state: dict = {"stage": "waiting"}
        self.watchers: set[asyncio.Queue] = set()

    def show(self, **changes) -> None:
        self.state = self.state | changes
        for queue in self.watchers:
            queue.put_nowait(self.state)

    async def events(self):
        queue: asyncio.Queue = asyncio.Queue()
        queue.put_nowait(self.state)
        self.watchers.add(queue)
        try:
            while True:
                yield f"data: {json.dumps(await queue.get())}\n\n"
        finally:
            self.watchers.discard(queue)


def build_app(on_stream: Callable[[PhoneLine, dict], Awaitable[None]], desk: Desk, line_options: dict | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    # [S4] connected, start, then sound. The first two say whose call this is.
    @app.websocket("/media")
    async def media(socket: WebSocket) -> None:
        await socket.accept()
        wire.read(await socket.receive_text(), ("connected",))
        start = wire.read(await socket.receive_text(), ("start",))["start"]
        outbox: asyncio.Queue[str] = asyncio.Queue()
        line = PhoneLine(outbox.put_nowait, start["streamSid"], **(line_options or {}))
        writer = asyncio.create_task(_write(socket, outbox), name="writer")
        agent = asyncio.create_task(on_stream(line, start), name="stream")
        try:
            while not line.closed.is_set():
                line.receive(wire.read(await socket.receive_text(), wire.FROM_CARRIER))
        except WebSocketDisconnect:
            line.hang_up()
        finally:
            await asyncio.gather(agent, return_exceptions=False)
            writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)

    @app.get("/nurse")
    def nurse() -> HTMLResponse:
        return HTMLResponse((PACKAGE_DIR / "console.html").read_text())

    @app.get("/nurse/events")
    def events() -> StreamingResponse:
        return StreamingResponse(desk.events(), media_type="text/event-stream")

    return app


async def _write(socket: WebSocket, outbox: asyncio.Queue) -> None:
    while True:
        await socket.send_text(await outbox.get())


class LocalServer:
    """uvicorn inside this event loop, on a free port. It refuses any address but this machine's own."""

    def __init__(self, app: FastAPI, port: int = 0, host: str = HOST):
        if host != HOST:
            raise ValueError(f"this build listens on {HOST} only, not {host}")
        self.server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning", ws="websockets-sansio", lifespan="off",
                                                    ws_ping_interval=None, timeout_graceful_shutdown=2))
        self.server.install_signal_handlers = lambda: None
        self.port, self.task = port, None

    async def __aenter__(self) -> "LocalServer":
        self.task = asyncio.create_task(self.server.serve(), name="server")
        while not self.server.started:
            await asyncio.sleep(0.01)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_) -> None:
        self.server.should_exit = True
        await self.task

    @property
    def media_url(self) -> str:
        return f"ws://{HOST}:{self.port}/media"
