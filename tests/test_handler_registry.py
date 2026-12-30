import unittest

from orchestration.handler_registry import HandlerRegistry


TEAMS = (
    "business_research",
    "product_development",
    "youtube_content",
    "marketing_and_sales",
    "automation_and_delivery",
    "finance_and_analytics",
    "quality_assurance",
)


class HandlerRegistryTests(unittest.TestCase):

    def setUp(self):
        self.registry = HandlerRegistry(TEAMS)

    def test_all_seven_teams_are_retained(self):
        self.assertEqual(self.registry.teams, TEAMS)
        self.assertEqual(self.registry.status()["total_teams"], 7)

    def test_register_known_team(self):
        handler = lambda context: "completed"
        self.registry.register_team("youtube_content", handler)
        self.assertIs(
            self.registry.resolve(("team:youtube_content",)),
            handler,
        )

    def test_unknown_team_is_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.register_team("unknown_team", lambda context: "ok")

    def test_unknown_capability_is_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.register("team:unknown_team", lambda context: "ok")

    def test_duplicate_team_names_are_rejected(self):
        with self.assertRaises(ValueError):
            HandlerRegistry(("youtube_content", "youtube_content"))

    def test_duplicate_registration_is_rejected(self):
        handler = lambda context: "ok"
        self.registry.register_team("youtube_content", handler)

        with self.assertRaises(ValueError):
            self.registry.register_team("youtube_content", handler)

    def test_non_callable_handler_is_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.register_team("youtube_content", "not callable")

    def test_unregistered_handler_does_not_resolve(self):
        self.assertIsNone(
            self.registry.resolve(("team:youtube_content",))
        )

    def test_unknown_capability_does_not_resolve(self):
        self.assertIsNone(
            self.registry.resolve(("team:unknown_team",))
        )

    def test_multiple_capabilities_do_not_resolve_to_one_handler(self):
        handler = lambda context: "ok"
        self.registry.register_team("youtube_content", handler)
        self.registry.register_team("quality_assurance", handler)

        self.assertIsNone(
            self.registry.resolve((
                "team:youtube_content",
                "team:quality_assurance",
            ))
        )

    def test_status_separates_registered_and_unavailable_teams(self):
        self.registry.register_team("youtube_content", lambda context: "ok")

        status = self.registry.status()

        self.assertEqual(status["registered_teams"], ("youtube_content",))
        self.assertEqual(status["total_teams"], 7)
        self.assertEqual(len(status["unavailable_teams"]), 6)
        self.assertNotIn("youtube_content", status["unavailable_teams"])

    def test_handler_mapping_cannot_be_modified(self):
        self.registry.register_team("youtube_content", lambda context: "ok")

        with self.assertRaises(TypeError):
            self.registry.handlers["team:quality_assurance"] = lambda context: "bad"


if __name__ == "__main__":
    unittest.main()
