"""Static files served by the local IDE reader."""
from http.server import BaseHTTPRequestHandler
import mimetypes
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")


class WebFileHandler(BaseHTTPRequestHandler):
    disable_nagle_algorithm = True

    def handle_one_request(self):
        # The base class assigns headers after reading them, before dispatch.
        self.headers = None
        try:
            super().handle_one_request()
        except ConnectionError:
            if self.headers is not None:
                raise
            self.close_connection = True

    def parse_request(self):
        # The idle timeout between files must not limit the next upload or stream.
        self.connection.settimeout(self.timeout)
        return super().parse_request()

    def reply_file(self, file, content):
        # Reuse reduces socket pressure while WebView2 loads the page.
        headers = ()
        if (self.headers.get("Connection", "").lower() == "keep-alive"
                and "Content-Length" not in self.headers and "Transfer-Encoding" not in self.headers):
            headers = (("Connection", "keep-alive"),)
        mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        try:
            self.reply(content, 200, mime, headers)
            if not self.close_connection:
                # Chromium can reuse an idle socket for a POST for up to 300 s.
                self.connection.settimeout(360)
        except Exception as exc:
            # The response may already be on the wire. Do not let do_GET append another.
            self.close_connection = True
            if not isinstance(exc, OSError):
                self.server.handle_error(self.request, self.client_address)
