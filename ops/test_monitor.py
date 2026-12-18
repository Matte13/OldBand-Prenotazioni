import unittest
from unittest.mock import patch

import monitor


def service(name, health="healthy"):
    return name, {"Status": "running", "Paused": False, "Health": {"Status": health}}


class MonitorTests(unittest.TestCase):
    @patch("monitor.diagnose", return_value=("Errore", "app"))
    def test_limit(self, probe):
        state = {}
        attempts = [monitor.check(state, t) for t in range(0, 1080, 60)]
        self.assertEqual([i for i, target in enumerate(attempts) if target], [2, 17])

    @patch("monitor.diagnose")
    def test_reset(self, probe):
        state = {}
        for t, target in enumerate(["app", "app", "", "app", "proxy", "proxy"]):
            probe.return_value = ("test", target)
            self.assertIsNone(monitor.check(state, t * 60))
        self.assertIsNone(monitor.check(state, 600))

    @patch("monitor.output", return_value="invalid")
    @patch("monitor.inspect_service")
    def test_diagnosis(self, inspect, request):
        services = [service(name) for name in ("db", "app", "proxy")]
        inspect.side_effect = services
        self.assertEqual(monitor.diagnose()[1], "proxy")
        services[1] = service("app", "unhealthy")
        inspect.side_effect = services
        self.assertEqual(monitor.diagnose()[1], "app")
        services[0] = service("db", "unhealthy")
        inspect.side_effect = services
        self.assertFalse(monitor.diagnose()[1])
        services[0] = service("db")
        services[1][1]["Status"] = "exited"
        inspect.side_effect = services
        self.assertFalse(monitor.diagnose()[1])

    @patch("monitor.inspect_service", side_effect=service)
    @patch("monitor.output", return_value='{"status":"ok"}')
    def test_healthy(self, request, inspect):
        self.assertEqual(monitor.diagnose(), ("OK", ""))
