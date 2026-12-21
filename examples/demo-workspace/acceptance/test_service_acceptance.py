"""Protected acceptance oracle for the ASEE demonstration service.

ASEE refuses provider patches to this directory. These tests are the trusted
measurement surface; the engineering backend may change src/, not this oracle.
"""

import json
import threading
import unittest
from urllib.request import urlopen
from urllib.error import HTTPError

from src.app import make_server


class ServiceAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server(host="127.0.0.1", port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        host, port = cls.server.server_address
        cls.base_url = f"http://{host}:{port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_health_endpoint(self):
        with urlopen(self.base_url + "/health", timeout=3) as response:
            self.assertEqual(response.status, 200)
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["status"], "ok")

    def test_capability_endpoint(self):
        with urlopen(self.base_url + "/capabilities", timeout=3) as response:
            self.assertEqual(response.status, 200)
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["service"], "verified-capability-demo")
        self.assertIn("capability_status", payload)

    def test_unknown_endpoint_is_404(self):
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base_url + "/not-found", timeout=3)
        self.assertEqual(error.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
