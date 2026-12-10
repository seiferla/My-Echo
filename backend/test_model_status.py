"""Integration tests for the model download status endpoint against a real Postgres.

Locally: `npx supabase start`. In CI: a Postgres service container.
"""
import os
import unittest
from unittest.mock import patch

from fastapi import Request
from fastapi.testclient import TestClient

import main
from auth import current_user
from testutils import FAST_MOCK, TEST_DB, USER_A, USER_B, clear_user_data, prepare_schema


class _ModelStatusTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prepare_schema()
        cls.enterClassContext(patch.dict(os.environ, {"DATABASE_URL": TEST_DB, **FAST_MOCK}))
        cls.client = cls.enterClassContext(TestClient(main.app))
        cls.addClassCleanup(main.app.dependency_overrides.clear)

    def as_user(self, user_id):
        def user(request: Request):
            request.state.user_id = user_id
            return user_id

        main.app.dependency_overrides[current_user] = user

    def setUp(self):
        clear_user_data()
        self.as_user(USER_A)


class TestModelStatus(_ModelStatusTestCase):
    def test_new_user_has_no_status(self):
        r = self.client.get("/stats/models")

        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json())

    def test_post_and_get_status(self):
        r = self.client.post("/stats/models", json={"voskDe": "ready", "qwen3": "ready"})

        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/stats/models").json(), {"voskDe": "ready", "qwen3": "ready"})

    def test_status_is_per_user(self):
        self.client.post("/stats/models", json={"voskDe": "ready", "qwen3": "pending"})

        self.as_user(USER_B)
        self.assertIsNone(self.client.get("/stats/models").json())

    def test_invalid_status_is_rejected(self):
        r = self.client.post("/stats/models", json={"voskDe": "nope", "qwen3": "ready"})

        self.assertEqual(r.status_code, 422)


if __name__ == "__main__":
    unittest.main()
