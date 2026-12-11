import unittest

from app.voice import PlaybackManager, VoiceSessionManager, validate_audio


class VoiceValidationTests(unittest.TestCase):
    def test_empty_audio_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            validate_audio(b"", "audio/webm", "recording.webm", 100)

    def test_unsupported_audio_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            validate_audio(b"data", "application/octet-stream", "recording.bin", 100)

    def test_audio_size_is_limited(self):
        with self.assertRaisesRegex(ValueError, "exceeds"):
            validate_audio(b"1234", "audio/webm", "recording.webm", 3)

    def test_valid_audio_returns_safe_extension(self):
        self.assertEqual(
            validate_audio(b"\x1a\x45\xdf\xa3" + b"\x00" * 20 + b"webm", "audio/webm", "recording.webm", 100),
            ".webm",
        )

    def test_mismatched_mime_and_extension_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "do not match"):
            validate_audio(b"RIFF" + b"\x00" * 4 + b"WAVE", "audio/webm", "recording.wav", 100)

    def test_invalid_signature_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "does not match"):
            validate_audio(b"not audio", "audio/wav", "recording.wav", 100)

    def test_wav_signature_is_accepted(self):
        wav_header = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 16
        self.assertEqual(validate_audio(wav_header, "audio/wav", "recording.wav", 100), ".wav")


class VoiceSessionTests(unittest.TestCase):
    def test_only_one_session_can_be_active_and_cancel_is_idempotent(self):
        sessions = VoiceSessionManager()
        session_id = sessions.create()
        self.assertTrue(sessions.set_generation(session_id, 7))
        with self.assertRaisesRegex(RuntimeError, "already active"):
            sessions.create()
        self.assertTrue(sessions.active(session_id))
        self.assertTrue(sessions.cancel(session_id))
        self.assertFalse(sessions.cancel(session_id))

    def test_cancelled_session_cannot_be_reused_but_new_session_can_start(self):
        sessions = VoiceSessionManager()
        first = sessions.create()
        self.assertTrue(sessions.cancel(first))
        second = sessions.create()
        self.assertNotEqual(first, second)

    def test_expired_session_does_not_block_fresh_session(self):
        sessions = VoiceSessionManager()
        first = sessions.create()
        sessions._session_timeout_seconds = 0
        second = sessions.create()
        self.assertNotEqual(first, second)


class PlaybackTests(unittest.TestCase):
    def test_playback_remains_active_until_explicit_completion(self):
        playback = PlaybackManager()
        playback_id = playback.start(4)
        self.assertTrue(playback.active(playback_id))
        with self.assertRaises(RuntimeError):
            playback.start(5)
        self.assertEqual(playback.finish(playback_id), 4)
        self.assertFalse(playback.active(playback_id))

    def test_stale_playback_completion_does_not_finish_new_playback(self):
        playback = PlaybackManager()
        first = playback.start(1)
        self.assertEqual(playback.finish(first), 1)
        second = playback.start(2)
        self.assertIsNone(playback.finish(first))
        self.assertEqual(playback.finish(second), 2)


if __name__ == "__main__":
    unittest.main()
