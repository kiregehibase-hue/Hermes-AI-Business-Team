import json
import tempfile
import unittest
from pathlib import Path

from infrastructure.vps.config import (
    VPSConfigError,
    load_vps_config,
    validate_vps_config,
)


class VPSConfigTests(unittest.TestCase):
    def valid_config(self):
        return {
            "schema_version": 1,
            "enabled": True,
            "provider": "generic",
            "host": "192.0.2.10",
            "port": 22,
            "username": "hermes",
            "ssh_key_path": "C:/keys/hermes",
        }

    def test_disabled_by_default(self):
        config = validate_vps_config({"schema_version": 1})
        self.assertFalse(config.enabled)
        self.assertEqual(config.port, 22)

    def test_valid_enabled_config(self):
        config = validate_vps_config(self.valid_config())
        self.assertTrue(config.enabled)
        self.assertEqual(config.host, "192.0.2.10")
        self.assertEqual(config.username, "hermes")

    def test_missing_ssh_settings_rejected_when_enabled(self):
        with self.assertRaises(VPSConfigError):
            validate_vps_config({
                "schema_version": 1,
                "enabled": True,
            })

    def test_invalid_port_rejected(self):
        for port in (0, 65536, True, "22"):
            with self.subTest(port=port):
                data = self.valid_config()
                data["port"] = port
                with self.assertRaises(VPSConfigError):
                    validate_vps_config(data)

    def test_invalid_health_interval_rejected(self):
        for interval in (0, 4, 3601, True, 10.5):
            with self.subTest(interval=interval):
                data = self.valid_config()
                data["health_check_interval_seconds"] = interval
                with self.assertRaises(VPSConfigError):
                    validate_vps_config(data)

    def test_invalid_restart_limit_rejected(self):
        for limit in (-1, 21, True, "5"):
            with self.subTest(limit=limit):
                data = self.valid_config()
                data["restart_limit"] = limit
                with self.assertRaises(VPSConfigError):
                    validate_vps_config(data)

    def test_unsafe_install_paths_rejected(self):
        for path in ("/", "/opt/../etc", "relative/path"):
            with self.subTest(path=path):
                data = self.valid_config()
                data["install_dir"] = path
                with self.assertRaises(VPSConfigError):
                    validate_vps_config(data)

    def test_invalid_service_name_rejected(self):
        for name in ("", "../service", "service name", "-service"):
            with self.subTest(name=name):
                data = self.valid_config()
                data["service_name"] = name
                with self.assertRaises(VPSConfigError):
                    validate_vps_config(data)

    def test_unknown_configuration_keys_rejected(self):
        data = self.valid_config()
        data["password"] = "must-not-be-supported"
        with self.assertRaises(VPSConfigError):
            validate_vps_config(data)

    def test_unsupported_provider_rejected(self):
        data = self.valid_config()
        data["provider"] = "unknown"
        with self.assertRaises(VPSConfigError):
            validate_vps_config(data)

    def test_non_object_rejected(self):
        with self.assertRaises(VPSConfigError):
            validate_vps_config([])

    def test_unsupported_schema_rejected(self):
        data = self.valid_config()
        data["schema_version"] = 2
        with self.assertRaises(VPSConfigError):
            validate_vps_config(data)

    def test_loads_json_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vps.json"
            path.write_text(
                json.dumps(self.valid_config()),
                encoding="utf-8",
            )
            config = load_vps_config(path)
            self.assertEqual(config.host, "192.0.2.10")

    def test_invalid_json_reports_location(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vps.json"
            path.write_text("{invalid", encoding="utf-8")
            with self.assertRaisesRegex(VPSConfigError, "line 1"):
                load_vps_config(path)


if __name__ == "__main__":
    unittest.main()
