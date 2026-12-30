import json
from pathlib import Path
import unittest

from master.config import ConfigurationError, validate_config


class SkillRootsConfigTests(unittest.TestCase):
    def setUp(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "config"
            / "business_team.json"
        )
        self.config = json.loads(path.read_text(encoding="utf-8-sig"))

    def test_missing_roots_defaults_to_empty(self):
        self.config.pop("skill_roots", None)
        result = validate_config(self.config)
        self.assertEqual(result["skill_roots"], [])

    def test_accepts_unique_nonempty_roots(self):
        self.config["skill_roots"] = ["skills", "D:/shared-skills"]
        result = validate_config(self.config)
        self.assertEqual(
            result["skill_roots"],
            ["skills", "D:/shared-skills"],
        )

    def test_rejects_non_list(self):
        self.config["skill_roots"] = "skills"
        with self.assertRaises(ConfigurationError):
            validate_config(self.config)

    def test_rejects_blank_root(self):
        self.config["skill_roots"] = ["skills", "  "]
        with self.assertRaises(ConfigurationError):
            validate_config(self.config)

    def test_rejects_non_string_root(self):
        self.config["skill_roots"] = ["skills", 42]
        with self.assertRaises(ConfigurationError):
            validate_config(self.config)

    def test_rejects_duplicate_roots(self):
        self.config["skill_roots"] = ["skills", "skills"]
        with self.assertRaises(ConfigurationError):
            validate_config(self.config)


if __name__ == "__main__":
    unittest.main()

