"""Serve a built Zeo SPA locally; never proxy API or file requests to HTML."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1] / 'frontend' / 'build'

class PreviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if not path.startswith(('/api/', '/static/')) and not Path(path).suffix:
            self.path = '/index.html'
        super().do_GET()

if __name__ == '__main__':
    print('Zeo preview: http://127.0.0.1:3102', flush=True)
    ThreadingHTTPServer(('127.0.0.1', 3102), PreviewHandler).serve_forever()
