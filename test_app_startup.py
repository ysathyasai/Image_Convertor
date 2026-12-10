"""Exercise the documented launcher with a real loopback HTTP server."""

from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
import time
import unittest


APP = Path(__file__).with_name("Image_Convertor.py").resolve()
LOOPBACK = "127.0.0.1"


def fetch(port, path):
    with closing(HTTPConnection(LOOPBACK, port, timeout=1)) as connection:
        connection.request("GET", path)
        with closing(connection.getresponse()) as response:
            return response.status, response.getheader("Content-Type", ""), response.read()


class ServerStartupTest(unittest.TestCase):
    def test_documented_app_serves_health_and_html_on_loopback(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((LOOPBACK, 0))
            port = probe.getsockname()[1]

        command = [
            sys.executable, "-m", "streamlit", "run", str(APP),
            f"--server.address={LOOPBACK}", f"--server.port={port}",
            "--server.headless=true", "--server.fileWatcherType=none",
            "--browser.gatherUsageStats=false",
        ]
        with TemporaryDirectory() as cwd, TemporaryFile() as log:
            process = subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 20
                while process.poll() is None and time.monotonic() < deadline:
                    try:
                        status, _, body = fetch(port, "/_stcore/health")
                        if status == 200 and body.strip() == b"ok":
                            break
                    except (OSError, HTTPException):
                        pass
                    time.sleep(0.10)
                else:
                    log.seek(0)
                    self.fail("Streamlit did not report ready on loopback:\n" + log.read(4000).decode(errors="replace"))

                status, content_type, body = fetch(port, "/")
                self.assertEqual(status, 200)
                self.assertIn("text/html", content_type)
                self.assertIn(b'id="root"', body)
                self.assertIsNone(process.poll())
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
