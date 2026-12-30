import unittest

from infrastructure.vps.config import validate_vps_config
from infrastructure.vps.plan import build_deployment_plan


class DeploymentPlanTests(unittest.TestCase):
    def test_disabled_configuration_produces_no_steps(self):
        config = validate_vps_config({"schema_version": 1})
        plan = build_deployment_plan(config)

        self.assertEqual(plan.status, "disabled")
        self.assertEqual(plan.steps, ())
        self.assertFalse(plan.execution_enabled)

    def test_enabled_configuration_produces_review_plan(self):
        config = validate_vps_config({
            "schema_version": 1,
            "enabled": True,
            "provider": "generic",
            "host": "192.0.2.10",
            "username": "hermes",
            "ssh_key_path": "C:/keys/hermes",
        })
        plan = build_deployment_plan(config)

        self.assertEqual(plan.status, "ready_for_review")
        self.assertEqual(plan.host, "192.0.2.10")
        self.assertEqual(plan.port, 22)
        self.assertGreater(len(plan.steps), 0)

    def test_execution_is_never_enabled_by_plan_builder(self):
        config = validate_vps_config({
            "schema_version": 1,
            "enabled": True,
            "host": "192.0.2.10",
            "username": "hermes",
            "ssh_key_path": "C:/keys/hermes",
        })
        plan = build_deployment_plan(config)

        self.assertFalse(plan.execution_enabled)
        self.assertTrue(plan.requires_explicit_approval)

    def test_every_deployment_step_requires_approval(self):
        config = validate_vps_config({
            "schema_version": 1,
            "enabled": True,
            "host": "192.0.2.10",
            "username": "hermes",
            "ssh_key_path": "C:/keys/hermes",
        })
        plan = build_deployment_plan(config)

        self.assertTrue(plan.steps)
        self.assertTrue(
            all(step.requires_explicit_approval for step in plan.steps)
        )

    def test_plan_contains_recovery_and_health_checks(self):
        config = validate_vps_config({
            "schema_version": 1,
            "enabled": True,
            "host": "192.0.2.10",
            "username": "hermes",
            "ssh_key_path": "C:/keys/hermes",
        })
        plan = build_deployment_plan(config)
        step_ids = {step.step_id for step in plan.steps}

        self.assertIn("verify_health", step_ids)
        self.assertIn("verify_recovery", step_ids)
        self.assertIn("enable_service", step_ids)

    def test_invalid_input_type_rejected(self):
        with self.assertRaises(TypeError):
            build_deployment_plan({})


if __name__ == "__main__":
    unittest.main()
