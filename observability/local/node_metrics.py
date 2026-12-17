"""Local fixed-target metrics bridge. Runs only inside the Node network namespace."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import compare_digest
from threading import BoundedSemaphore

ROUTES = {
    '/node': (31888, '/metrics', 'x-praxis-node-token', 'node'),
    '/relay': (31910, '/metrics', 'x-praxis-monitoring-token', 'relay'),
    '/runtime': (31888, '/internal/monitoring/v2/runtime-metrics', 'x-praxis-node-token', 'node'),
}
SLOTS = {path: BoundedSemaphore(1) for path in ROUTES}


def credential(name):
    value = (Path('/credentials') / name).read_text().strip()
    if not value:
        raise ValueError('empty local credential')
    return value


def scrape(path):
    port, uri, header, name = ROUTES[path]
    conn = HTTPConnection('127.0.0.1', port, timeout=7)
    try:
        conn.request('GET', uri, headers={header: credential(name)})
        response = conn.getresponse()
        content_type = response.getheader('Content-Type', '')
        if response.status != 200 or not content_type.startswith(('application/openmetrics-text', 'text/plain')):
            raise ValueError('unavailable')
        body = response.read(2097153)
        if len(body) > 2097152 or not body:
            raise ValueError('invalid metrics size')
        return content_type, body
    finally:
        conn.close()


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path not in ROUTES:
            return self.send_error(404)
        if not compare_digest(self.headers.get('Authorization','').encode(), ('Bearer '+credential('scrape')).encode()):
            return self.send_error(401)
        slot = SLOTS[self.path]
        if not slot.acquire(blocking=False):
            return self.send_error(429)
        try:
            content_type, data = scrape(self.path)
            self.send_response(200)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (OSError, ValueError):
            self.send_error(503)
        finally:
            slot.release()


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 31989), Bridge).serve_forever()
