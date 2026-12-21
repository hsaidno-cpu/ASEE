import json
import threading
import unittest
from urllib.request import urlopen
from urllib.error import HTTPError

from src.app import make_server


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server(port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_health_endpoint(self):
        with urlopen(self.base + "/health", timeout=2) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.read()), {"status": "ok"})

    def test_capability_endpoint(self):
        with urlopen(self.base + "/capabilities", timeout=2) as response:
            payload = json.loads(response.read())
            self.assertEqual(payload["service"], "verified-capability-demo")
            self.assertEqual(payload["capability_status"], "IMPLEMENTED")

    def test_unknown_endpoint_is_404(self):
        with self.assertRaises(HTTPError) as ctx:
            urlopen(self.base + "/missing", timeout=2)
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
