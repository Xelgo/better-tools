"""Static files served by the local IDE reader."""
from http.server import BaseHTTPRequestHandler
import mimetypes
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")


class WebFileHandler(BaseHTTPRequestHandler):
    def parse_request(self):
        # The idle timeout between files must not limit the next upload or stream.
        self.connection.settimeout(self.timeout)
        return super().parse_request()

    def reply_file(self, file, content):
        # A socket per script can exhaust Winsock buffers when WebView2 loads the page.
        headers = ()
        if (self.headers.get("Connection", "").lower() == "keep-alive"
                and "Content-Length" not in self.headers and "Transfer-Encoding" not in self.headers):
            headers = (("Connection", "keep-alive"),)
        mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self.reply(content, 200, mime, headers)
        if not self.close_connection:
            self.connection.settimeout(5)
