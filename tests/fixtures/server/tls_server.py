"""A Recce server on a real loopback socket, over TLS or plain HTTP, with what reached it."""

import contextlib
import socket
import threading
import time

import uvicorn


class Served:
    def __init__(self, url: str) -> None:
        self.url = url
        self.requests: list[str] = []


@contextlib.contextmanager
def serve(app, identity=None, port: int = 0):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    scheme = "https" if identity else "http"
    served = Served(f"{scheme}://127.0.0.1:{sock.getsockname()[1]}")

    async def counted(scope, receive, send):
        if scope["type"] == "http":
            served.requests.append(f"{scope['method']} {scope['path']}")
        await app(scope, receive, send)

    ssl_files = {}
    if identity:
        ssl_files = {
            "ssl_certfile": str(identity.cert_path),
            "ssl_keyfile": str(identity.key_path),
        }
    server = uvicorn.Server(
        uvicorn.Config(counted, log_level="warning", timeout_graceful_shutdown=1, **ssl_files)
    )
    thread = threading.Thread(target=server.run, args=([sock],), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "the server did not start"
        time.sleep(0.01)
    try:
        yield served
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
