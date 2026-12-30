import unittest
patterns=['test_expired_lease_recovery.py','test_task_leases.py','test_worker_runner.py',
          'test_worker_dispatcher.py','test_master_worker_lifecycle.py','test_automation_scheduler.py',
          'test_action_approvals.py','test_secure_http_transport.py','test_business_coordinator.py']
suite=unittest.TestSuite()
for pattern in patterns:
 suite.addTests(unittest.defaultTestLoader.discover('tests',pattern=pattern))
result=unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(not result.wasSuccessful())
