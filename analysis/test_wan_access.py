"""Offline checks for the isolated iroh command and redaction."""
import ipaddress
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import wan_access
import wan_no_proxy


class Access(unittest.TestCase):
    def test_isolated(self):
        env = {"HTTP_PROXY": "x", "https_proxy": "y", "AlL_Proxy": "z",
               "SOCKS_PROXY": "s", "no_proxy": "old", "KEEP": "untouched"}
        with patch.dict(os.environ, env, clear=True), patch("subprocess.run") as run:
            run.return_value.returncode = 7
            self.assertEqual(wan_no_proxy.launch(["idle", "run", "--access"]), 7)
            self.assertEqual(run.call_args.kwargs["env"],
                             {"NO_PROXY": "*", "no_proxy": "*", "KEEP": "untouched"})
            self.assertEqual(os.environ["HTTP_PROXY"], "x")
            self.assertEqual(run.call_args.args[0][2:], [str(HERE/"wan_idle.py"), "run", "--access"])
        with self.assertRaises(ValueError):
            wan_no_proxy.launch(["other"])

    def test_no_addresses(self):
        for value, label in [("127.0.0.1", "loopback"), ("::1", "loopback"),
                             ("198.18.0.1", "benchmark"), ("192.168.0.4", "non-global"),
                             ("8.8.8.8", "global")]:
            self.assertEqual(wan_access.category(ipaddress.ip_address(value)), label)


if __name__ == "__main__":
    unittest.main()
