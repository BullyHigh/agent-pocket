"""One local X11 viewer per authenticated WebSocket, without a VNC listener."""

import asyncio
import os
import socket
from contextlib import asynccontextmanager, suppress

from fastapi import WebSocketDisconnect


@asynccontextmanager
async def viewer(display):
    # In inetd mode x11vnc exchanges RFB on the inherited connected socket.
    local, child = socket.socketpair()
    with local:
        local.setblocking(False)
        with child:
            proc = await asyncio.create_subprocess_exec(
                "x11vnc",
                "-norc",
                "-inetd",
                "-q",
                "-display",
                display,
                "-once",
                "-nopw",
                "-noremote",
                "-nocmds",
                "-nosel",
                stdin=child,
                stdout=child,
                stderr=asyncio.subprocess.DEVNULL,
            )
        try:
            yield local
        finally:
            local.close()
            await stop(proc)


async def stop(proc):
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), timeout=1)
    except TimeoutError:
        with suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()


async def paste(display, text):
    # X11 has too few spare keycodes to map a whole sentence of Unicode.
    # Feed xclip via stdin and only send Ctrl+V once it owns the selection.
    clip = await asyncio.create_subprocess_exec(
        "xclip",
        "-display",
        display,
        "-selection",
        "clipboard",
        "-quiet",
        stdin=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        clip.stdin.write(text.encode())
        clip.stdin.close()
        async with asyncio.timeout(3):
            await clip.stderr.readuntil(b"selection request number 1")
            keys = await asyncio.create_subprocess_exec(
                "xdotool",
                "key",
                "ctrl+v",
                env={**os.environ, "DISPLAY": display},
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                if await keys.wait():
                    raise OSError("failed to paste")
            finally:
                await stop(keys)
            # Allow the focused application to request the UTF-8 selection.
            await asyncio.sleep(0.5)
    finally:
        await stop(clip)


async def stream(ws, display):
    loop = asyncio.get_running_loop()

    async def screen(peer):
        while data := await loop.sock_recv(peer, 64 * 1024):
            await ws.send_bytes(data)
        return 1011

    async def inputs(peer):
        while True:
            event = await ws.receive()
            if event["type"] == "websocket.disconnect":
                raise WebSocketDisconnect()
            text = event.get("text")
            if text is not None:
                if not text or len(text) > 500:
                    return 1008
                try:
                    await paste(display, text)
                except (
                    OSError,
                    TimeoutError,
                    asyncio.IncompleteReadError,
                    asyncio.LimitOverrunError,
                ):
                    await ws.send_text("failed")
                else:
                    await ws.send_text("typed")
                continue
            data = event.get("bytes")
            if data is None or len(data) > 2048:
                return 1008
            await loop.sock_sendall(peer, data)

    async with viewer(display) as peer:
        tasks = [asyncio.create_task(f(peer)) for f in (screen, inputs)]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            return next(iter(done)).result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
