"""Counts what a process really asks PostgreSQL: a proxy between the two that reads along.

Every statement counts, also ``BEGIN``, ``COMMIT`` and the pool's ``SELECT 1``, whichever
library or thread sent it. Nothing in the process under test is changed.
"""

from __future__ import annotations

import collections
import re
import socket
import threading

_FRONTEND_LENGTH = 4


class StatementCounter:
    """``dsn`` goes to the process under test; ``count`` is what it has sent since ``reset``."""

    def __init__(self, dsn: str) -> None:
        found = dict(part.split("=", 1) for part in dsn.split())
        host, port = found.pop("host"), found.pop("port", "5432")
        self._target = (host, int(port))
        self._listener = socket.create_server(("127.0.0.1", 0))
        rest = " ".join(f"{key}={value}" for key, value in found.items())
        here = self._listener.getsockname()[1]
        # In the clear, so that the proxy can read the statements.
        self.dsn = f"host=127.0.0.1 port={here} {rest} sslmode=disable gssencmode=disable"
        self.statements: collections.Counter[str] = collections.Counter()
        self._lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    @property
    def count(self) -> int:
        with self._lock:
            return sum(self.statements.values())

    def reset(self) -> None:
        with self._lock:
            self.statements.clear()

    def close(self) -> None:
        self._listener.close()

    def _connect(self) -> socket.socket:
        host, port = self._target
        if host.startswith("/"):
            server = socket.socket(socket.AF_UNIX)
            server.connect(f"{host}/.s.PGSQL.{port}")
            return server
        return socket.create_connection(self._target)

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            server = self._connect()
            for source, sink, reads in ((client, server, True), (server, client, False)):
                threading.Thread(
                    target=self._pass_on, args=(source, sink, reads), daemon=True
                ).start()

    def _pass_on(self, source: socket.socket, sink: socket.socket, reads: bool) -> None:
        pending, greeted = b"", False
        try:
            while data := source.recv(65536):
                sink.sendall(data)
                if not reads:
                    continue
                pending += data
                # The first message has no type byte.
                while len(pending) >= (head := _FRONTEND_LENGTH + greeted):
                    size = int.from_bytes(pending[head - _FRONTEND_LENGTH : head], "big") + greeted
                    if len(pending) < size:
                        break
                    if greeted:
                        self._note(pending[:1], pending[head:size])
                    pending, greeted = pending[size:], True
        except OSError:
            pass
        finally:
            for end in (source, sink):
                try:
                    end.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def _note(self, kind: bytes, body: bytes) -> None:
        # Q: a plain query. P: the text of one with parameters (parsed once, run once here,
        # because the studio does not use prepared statements).
        if kind == b"Q":
            text = body
        elif kind == b"P":
            text = body.split(b"\0", 1)[1]
        else:
            return
        words = re.sub(r"\s+", " ", text.split(b"\0", 1)[0].decode(errors="replace")).strip()
        with self._lock:
            self.statements[words[:120]] += 1
