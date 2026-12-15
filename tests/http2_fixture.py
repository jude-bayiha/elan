"""Serve the same loopback fixture over multiplexed TLS with equal stream weights."""
from email.message import Message
from io import BytesIO
import threading

from h2.config import H2Configuration
from h2.connection import H2Connection
from h2.events import ConnectionTerminated, DataReceived, RequestReceived, StreamEnded, StreamReset

from . import dispatch


def handle(socket, server):
    connection = H2Connection(config=H2Configuration(client_side=False, header_encoding="utf-8"))
    lock = threading.Condition()
    requests = {}
    connection.initiate_connection()
    socket.sendall(connection.data_to_send())

    class Stream:
        """Minimal request adapter. Each stream uses the same 4096-byte pacer as HTTP/1.1."""

        def __init__(self, event):
            self.server = server
            self.id = event.stream_id
            self.headers = Message()
            for name, value in event.headers:
                if name == ":path":
                    self.path = value
                elif not name.startswith(":"):
                    self.headers[name] = value
            self.request = bytearray()
            self.response = []
            self.remaining = 0
            self.wfile = self

        def send_response(self, status):
            self.response.append((":status", str(status)))

        def send_header(self, name, value):
            self.response.append((name.lower(), value))
            if name.lower() == "content-length":
                self.remaining = int(value)

        def end_headers(self):
            with lock:
                connection.send_headers(self.id, self.response, end_stream=not self.remaining)
                socket.sendall(connection.data_to_send())

        def write(self, data):
            with lock:
                assert lock.wait_for(lambda: connection.local_flow_control_window(self.id) >= len(data), 8)
                self.remaining -= len(data)
                connection.send_data(self.id, data, end_stream=not self.remaining)
                socket.sendall(connection.data_to_send())

        def run(self):
            self.rfile = BytesIO(self.request)
            dispatch.serve(self)

    while data := socket.recv(65536):
        with lock:
            for event in connection.receive_data(data):
                if isinstance(event, RequestReceived):
                    requests[event.stream_id] = Stream(event)
                elif isinstance(event, DataReceived):
                    connection.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
                    requests[event.stream_id].request.extend(event.data)
                elif isinstance(event, StreamEnded):
                    stream = requests.pop(event.stream_id)
                    threading.Thread(target=stream.run, daemon=True).start()
                elif isinstance(event, StreamReset):
                    server.results.append("reset")
                elif isinstance(event, ConnectionTerminated):
                    return
            socket.sendall(connection.data_to_send())
            lock.notify_all()
