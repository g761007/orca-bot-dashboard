"""The server that serve() starts."""
import os
import socket
import tempfile
import unittest
from unittest import mock

from dashboard import server


class ServeTest(unittest.TestCase):
    def test_many_connections_can_wait_at_once(self):
        connected = []

        def burst(httpd):  # nothing is accepted meanwhile, so every connection has to queue
            clients = []
            try:
                for _ in range(60):
                    clients.append(socket.create_connection(httpd.server_address, timeout=2))
            except OSError:
                pass
            connected.append((httpd.server_address[0], len(clients)))
            for c in clients:
                c.close()

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(server.Server, "serve_forever", burst):
            server.serve(os.path.join(tmp, "t.sqlite3"), port, log=lambda *_: None)
        self.assertEqual(connected, [("127.0.0.1", 60)])


if __name__ == "__main__":
    unittest.main()
