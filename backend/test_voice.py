"""Integration tests for the voice clone endpoints (G3) against a real Postgres.

Locally: `npx supabase start`. In CI: a Postgres service container.
"""
import base64
import os
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import main
from auth import current_user
from testutils import MARKER, TEST_DB, USER_A, USER_B, LogCapture, clear_user_data, prepare_schema


class _VoiceTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prepare_schema()
        cls.enterClassContext(patch.dict(os.environ, {"DATABASE_URL": TEST_DB}))
        cls.client = cls.enterClassContext(TestClient(main.app))  # runs the lifespan: opens the pool
        cls.addClassCleanup(main.app.dependency_overrides.clear)

    def as_user(self, user_id):
        """Acts as a signed-in user (normally the id comes from the token)."""
        main.app.dependency_overrides[current_user] = lambda: user_id

    def setUp(self):
        clear_user_data()
        self.as_user(USER_A)

    def _upload(self, name="My voice", content=b"audio-bytes", consent="true", filename="sample.mp3"):
        return self.client.post(
            "/voice",
            data={"name": name, "consent": consent},
            files={"file": (filename, content, "audio/mpeg")},
        )


class TestVoiceEndpoints(_VoiceTestCase):
    def test_get_voice_is_null_initially(self):
        self.assertIsNone(self.client.get("/voice").json())

    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-new"))
    def test_upload_clones_and_stores_the_voice(self):
        r = self._upload()

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["voiceId"], "voice-new")
        self.assertEqual(r.json()["name"], "My voice")
        self.assertGreater(r.json()["consentedAt"], 0)
        # The sample reached Mistral base64-encoded.
        main.mistral_tts.create_voice.assert_awaited_once()
        args, _ = main.mistral_tts.create_voice.call_args
        self.assertEqual(args[0].encode(), base64.b64encode(b"audio-bytes"))
        self.assertEqual(args[1], "sample.mp3")
        self.assertEqual(args[2], "My voice")

        # Stored for the next GET.
        self.assertEqual(self.client.get("/voice").json()["voiceId"], "voice-new")

    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-new"))
    def test_upload_without_consent_is_400(self):
        r = self._upload(consent="false")

        self.assertEqual(r.status_code, 400)
        main.mistral_tts.create_voice.assert_not_awaited()

    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-new"))
    def test_upload_with_blank_name_is_400(self):
        r = self._upload(name="   ")

        self.assertEqual(r.status_code, 400)
        main.mistral_tts.create_voice.assert_not_awaited()

    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-new"))
    def test_upload_empty_file_is_400(self):
        r = self._upload(content=b"")

        self.assertEqual(r.status_code, 400)
        main.mistral_tts.create_voice.assert_not_awaited()

    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-new"))
    def test_upload_too_large_is_413(self):
        with patch.object(main, "VOICE_MAX_BYTES", 4):
            r = self._upload(content=b"12345")

        self.assertEqual(r.status_code, 413)
        main.mistral_tts.create_voice.assert_not_awaited()

    @patch("mistral_tts.delete_voice", new=AsyncMock())
    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-a"))
    def test_delete_removes_the_voice(self):
        self._upload()

        r = self.client.delete("/voice")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"status": "deleted"})
        main.mistral_tts.delete_voice.assert_awaited_once_with("voice-a")
        self.assertIsNone(self.client.get("/voice").json())

        # A second delete finds nothing.
        self.assertEqual(self.client.delete("/voice").status_code, 404)


class TestVoiceMistralErrors(_VoiceTestCase):
    def _upload_first_voice(self):
        with patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-1")):
            self.assertEqual(self._upload().status_code, 200)

    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-2"))
    @patch("mistral_tts.delete_voice", new=AsyncMock(side_effect=Exception("gone")))
    def test_upload_goes_on_when_deleting_the_old_voice_fails(self):
        self._upload_first_voice()

        with LogCapture() as logs:
            r = self._upload(name="Second")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["voiceId"], "voice-2")
        self.assertTrue(any("could not delete old voice voice-1" in line for line in logs.lines), logs.lines)

    @patch("mistral_tts.create_voice", new=AsyncMock(side_effect=Exception("quota exceeded")))
    def test_upload_answers_502_and_stores_nothing_when_creation_fails(self):
        with LogCapture() as logs:
            r = self._upload(content=MARKER.encode())

        self.assertEqual(r.status_code, 502)
        self.assertIn("Mistral voice creation failed", r.json()["detail"])
        self.assertIn("quota exceeded", r.json()["detail"])
        self.assertIsNone(self.client.get("/voice").json())
        self.assertTrue(any("voice upload failed" in line for line in logs.lines), logs.lines)
        self.assertFalse([line for line in logs.lines if MARKER in line])

    @patch("mistral_tts.delete_voice", new=AsyncMock(side_effect=Exception("gone")))
    def test_delete_still_removes_the_stored_voice_when_mistral_fails(self):
        self._upload_first_voice()

        with LogCapture() as logs:
            r = self.client.delete("/voice")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"status": "deleted"})
        self.assertIsNone(self.client.get("/voice").json())
        self.assertTrue(any("could not delete voice voice-1 at Mistral" in line for line in logs.lines), logs.lines)


class _ReplaceVoiceTestCase(_VoiceTestCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.create_voice = self._start(
            "mistral_tts.create_voice", AsyncMock(side_effect=self._create)
        )
        self.delete_voice = self._start(
            "mistral_tts.delete_voice", AsyncMock(side_effect=self._delete)
        )
        self.new_voice_id = "voice-2"

    def _start(self, target, mock):
        patcher = patch(target, new=mock)
        patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    async def _create(self, *args):
        self.calls.append("create")
        if isinstance(self.new_voice_id, Exception):
            raise self.new_voice_id
        return self.new_voice_id

    async def _delete(self, voice_id):
        self.calls.append(f"delete:{voice_id}")

    def given_stored_voice(self, voice_id="voice-1"):
        self.new_voice_id = voice_id
        self.assertEqual(self._upload(name="First").status_code, 200)
        self.calls.clear()
        self.delete_voice.reset_mock()

    def _record_store_calls(self):
        real_set_user_voice = main.set_user_voice

        async def recording(*args):
            self.calls.append("store")
            return await real_set_user_voice(*args)

        self._start("main.set_user_voice", recording)

    def _stored_voice_id(self):
        return self.client.get("/voice").json()["voiceId"]


class TestUploadFailsWhileUserHasAVoice(_ReplaceVoiceTestCase):
    def test_answers_502_and_keeps_the_old_voice(self):
        self.given_stored_voice("voice-1")
        self.new_voice_id = RuntimeError("sample rejected")

        r = self._upload(name="Second")

        self.assertEqual(r.status_code, 502)
        self.assertEqual(self._stored_voice_id(), "voice-1")

    def test_does_not_delete_the_old_voice_at_mistral(self):
        self.given_stored_voice("voice-1")
        self.new_voice_id = RuntimeError("sample rejected")

        self._upload(name="Second")

        self.delete_voice.assert_not_awaited()


class TestUploadReplacesTheVoice(_ReplaceVoiceTestCase):
    def test_stores_the_new_voice_and_deletes_the_old_one(self):
        self.given_stored_voice("voice-1")
        self.new_voice_id = "voice-2"

        r = self._upload(name="Second")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["voiceId"], "voice-2")
        self.assertEqual(self._stored_voice_id(), "voice-2")
        self.delete_voice.assert_awaited_once_with("voice-1")

    def test_deletes_the_old_voice_after_the_new_one_is_created_and_stored(self):
        self.given_stored_voice("voice-1")
        self.new_voice_id = "voice-2"
        self._record_store_calls()

        self._upload(name="Second")

        self.assertEqual(self.calls, ["create", "store", "delete:voice-1"])


class TestDeletingTheOldVoiceFails(_ReplaceVoiceTestCase):
    def test_upload_still_succeeds_and_the_failure_is_logged(self):
        self.given_stored_voice("voice-1")
        self.new_voice_id = "voice-2"
        self.delete_voice.side_effect = RuntimeError("Mistral down")

        with self.assertLogs("myecho.tts", level="WARNING") as logs:
            r = self._upload(name="Second")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._stored_voice_id(), "voice-2")
        self.assertIn("could not delete old voice voice-1", "\n".join(logs.output))


class TestFirstUpload(_ReplaceVoiceTestCase):
    def test_deletes_nothing_at_mistral(self):
        self.new_voice_id = "voice-1"

        r = self._upload()

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._stored_voice_id(), "voice-1")
        self.delete_voice.assert_not_awaited()


class TestUploadReturnsTheSameVoiceId(_ReplaceVoiceTestCase):
    def test_does_not_delete_the_voice_it_just_stored(self):
        self.given_stored_voice("voice-1")
        self.new_voice_id = "voice-1"

        r = self._upload(name="Second")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._stored_voice_id(), "voice-1")
        self.delete_voice.assert_not_awaited()


class TestVoiceIsolation(_VoiceTestCase):
    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-a"))
    def test_other_user_cannot_see_or_delete_the_voice(self):
        self._upload()

        self.as_user(USER_B)
        self.assertIsNone(self.client.get("/voice").json())
        self.assertEqual(self.client.delete("/voice").status_code, 404)

        # USER_A's voice is untouched.
        self.as_user(USER_A)
        self.assertEqual(self.client.get("/voice").json()["voiceId"], "voice-a")


class TestAccountDeletion(_VoiceTestCase):
    @patch("mistral_tts.delete_voice", new=AsyncMock())
    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-a"))
    @patch("main.delete_supabase_user", new=AsyncMock())
    def test_delete_account_deletes_the_user_and_the_voice(self):
        self._upload()

        r = self.client.delete("/account")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"status": "deleted"})
        main.delete_supabase_user.assert_awaited_once_with(USER_A)
        main.mistral_tts.delete_voice.assert_awaited_once_with("voice-a")

    @patch("mistral_tts.delete_voice", new=AsyncMock())
    @patch("main.delete_supabase_user", new=AsyncMock())
    def test_delete_account_without_voice_still_deletes_the_user(self):
        r = self.client.delete("/account")

        self.assertEqual(r.status_code, 200, r.text)
        main.delete_supabase_user.assert_awaited_once_with(USER_A)
        main.mistral_tts.delete_voice.assert_not_awaited()

    @patch("mistral_tts.delete_voice", new=AsyncMock())
    @patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-a"))
    @patch("main.delete_supabase_user", new=AsyncMock(side_effect=Exception("boom")))
    def test_delete_account_fails_when_supabase_fails(self):
        self._upload()

        r = self.client.delete("/account")

        self.assertEqual(r.status_code, 502)
        main.mistral_tts.delete_voice.assert_not_awaited()

    @patch("mistral_tts.delete_voice", new=AsyncMock(side_effect=Exception("gone")))
    @patch("main.delete_supabase_user", new=AsyncMock())
    def test_delete_account_answers_deleted_when_the_mistral_voice_delete_fails(self):
        with patch("mistral_tts.create_voice", new=AsyncMock(return_value="voice-a")):
            self._upload()

        with LogCapture() as logs:
            r = self.client.delete("/account")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"status": "deleted"})
        main.delete_supabase_user.assert_awaited_once_with(USER_A)
        self.assertTrue(any("could not delete voice voice-a after account deletion" in line for line in logs.lines), logs.lines)
