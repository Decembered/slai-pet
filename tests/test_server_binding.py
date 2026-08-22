"""Desktop loopback binding regression."""

import unittest

from run_server import normalized_bind_host


class ServerBindingTests(unittest.TestCase):
    def test_localhost_is_normalized_to_one_loopback_address(self) -> None:
        self.assertEqual(normalized_bind_host("localhost"), "127.0.0.1")
        self.assertEqual(normalized_bind_host("LOCALHOST"), "127.0.0.1")

    def test_explicit_host_is_preserved(self) -> None:
        self.assertEqual(normalized_bind_host("0.0.0.0"), "0.0.0.0")


if __name__ == "__main__":
    unittest.main()
