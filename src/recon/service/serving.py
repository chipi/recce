"""Two listeners on one app: loopback over HTTP for the browser, other addresses over HTTPS.

A uvicorn server has one SSL setting, so the TLS listener is a second server on its own thread,
bound only to the addresses the phone is given. The browser cannot pin a certificate, so the
Studio UI keeps plain HTTP on loopback, which never leaves the machine.
"""

import socket
import ssl
import threading
import time

import uvicorn

from recon.service.stopping import REQUESTS_S
from recon.service.tls import TlsIdentity


def bind(ip: str, port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((ip, port))
    except OSError:
        sock.close()
        raise
    sock.listen(128)
    return sock


class HttpsListener:
    def __init__(
        self,
        app,
        ips: list[str],
        port: int,
        identity: TlsIdentity,
        context: ssl.SSLContext | None = None,
    ) -> None:
        """`context`, when given, serves in place of the identity's files as read once."""
        self.sockets: list[socket.socket] = []
        try:
            for ip in ips:
                self.sockets.append(bind(ip, port))
        except OSError:
            self._close()
            raise
        config = uvicorn.Config(
            app,
            ssl_certfile=str(identity.cert_path),
            ssl_keyfile=str(identity.key_path),
            ssl_context_factory=(lambda _config, _default: context) if context else None,
            timeout_graceful_shutdown=REQUESTS_S,
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(
            target=self.server.run, args=(self.sockets,), name="https-listener", daemon=True
        )

    @property
    def port(self) -> int:
        return self.sockets[0].getsockname()[1]

    def start(self, timeout_s: float = 10.0) -> None:
        self.thread.start()
        deadline = time.monotonic() + timeout_s
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                self.stop()
                raise RuntimeError("the HTTPS listener did not start")
            time.sleep(0.02)

    def stop(self) -> None:
        self.server.should_exit = True
        if self.thread.ident is not None:
            self.thread.join(10)
        self._close()

    def _close(self) -> None:
        for sock in self.sockets:
            sock.close()
