"""Voice cloning tests for the voice-cloning feature."""

import pytest
import base64
import tempfile
import wave
import struct
from pathlib import Path
from unittest.mock import patch, MagicMock

import numpy as np

from app.models.tts import TTSRequest, TTSResponse
from app.models.voices import VoiceProfile, list_voices, save_voice, get_voice, delete_voice, VoiceProfile
from app.services.voice_service import upload_voice_profile, list_voice_profiles, get_voice_profile, synthesize_with_voice, delete_voice_profile


def _make_mock_wav_base64(duration_sec: float = 5.0, sample_rate: int = 24000) -> str:
    """Generate a minimal valid WAV file as base64 for testing."""
    n_frames = int(sample_rate * duration_sec)
    t = np.linspace(0, duration_sec, n_frames, False)
    wave_data = np.sin(2 * np.pi * 440 * t) * 0.5
    wave_data = wave_data.astype(np.int16)
    wav_io = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    with wave.open(wav_io.name, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(wave_data.tobytes())
    wav_io.close()
    with open(wav_io.name, 'rb') as f:
        b64 = base64.b64encode(f.read()).decode('ascii')
    Path(wav_io.name).unlink(missing_ok=True)
    return b64


class TestVoiceProfiles:
    """Test voice profile management."""

    def test_list_voices_empty(self):
        """List empty voice profiles."""
        result = list_voices()
        assert result == []

    def test_save_and_get_voice(self):
        """Save and retrieve a voice profile."""
        profile = VoiceProfile(
            id="test-voice-1",
            name="Test Voice",
            description="A test voice profile",
            reference_audio_b64=_make_mock_wav_base64(),
        )
        save_voice(profile)
        retrieved = get_voice("test-voice-1")
        assert retrieved is not None
        assert retrieved.name == "Test Voice"
        assert retrieved.id == "test-voice-1"

    def test_delete_voice(self):
        """Delete a voice profile."""
        profile = VoiceProfile(
            id="test-voice-2",
            name="To Be Deleted",
            reference_audio_b64=_make_mock_wav_base64(),
        )
        save_voice(profile)
        result = delete_voice("test-voice-2")
        assert result is True
        assert get_voice("test-voice-2") is None

    def test_delete_nonexistent_voice(self):
        """Delete a voice profile that doesn't exist."""
        result = delete_voice("nonexistent-id")
        assert result is False


class TestVoiceCloningSynthesis:
    """Test voice cloning synthesis with stored profiles."""

    def test_synthesize_with_stored_voice(self):
        """Test synthesizing with a stored voice profile."""
        import torch
        import torchaudio
        from unittest.mock import patch, MagicMock

        profile = VoiceProfile(
            id="test-voice-3",
            name="Clone Test Voice",
            description="Voice for cloning tests",
            reference_audio_b64=_make_mock_wav_base64(),
        )
        save_voice(profile)

        with patch("app.services.tts_service.TTS") as mock_tts_class:
            mock_tts = MagicMock()
            mock_tts_instance = MagicMock()
            # Return 1 second of audio at 24kHz = 24000 samples
            mock_tts.return_value = mock_tts_instance
            mock_tts_instance.tts.return_value = [0.5] * 24000
            mock_tts_class.return_value = mock_tts_instance

            # Synthesize using the voice ID
            from app.models.tts import TTSRequest
            request = TTSRequest(
                text="Hello, this is cloned voice",
                language="en",
                voice_id=profile.id,
                speed=1.0,
            )

            from app.services.voice_service import synthesize_with_voice
            result = synthesize_with_voice(
                text="Hello, this is cloned voice",
                language="en",
                voice_id=profile.id,
                speed=1.0,
            )
            assert result is not None
            assert len(result.audio_base64) > 0
            assert result.duration_seconds > 0
            assert result.sample_rate == 24000

    @patch("app.services.tts_service.TTS")
    def test_synthesize_with_invalid_voice_id(self, mock_tts_class):
        """Test synthesizing with a voice ID that doesn't exist."""
        mock_tts_class.side_effect = None

        from app.models.tts import TTSRequest
        request = TTSRequest(
            text="Hello",
            language="en",
        )

        from app.services.voice_service import synthesize_with_voice
        with pytest.raises((RuntimeError, ValueError)):
            synthesize_with_voice(
                text="Hello",
                language="en",
                voice_id="nonexistent-id",
                speed=1.0,
            )


class TestTTSRequestModels:
    """Test TTS request model validation."""

    def test_tts_request_valid(self):
        """Test valid TTSRequest."""
        req = TTSRequest(text="Hello world", language="en")
        assert req.text == "Hello world"
        assert req.language == "en"
        assert req.speed == 1.0
        assert req.speaker_wav is None

    def test_tts_request_with_speaker(self):
        """Test TTSRequest with valid speaker WAV base64."""
        # Valid minimal WAV header: RIFF + size + WAVE + fmt chunk
        wav_data = (
            b"RIFF" + (36).to_bytes(4, "little") + b"WAVE"
            + b"fmt " + (16).to_bytes(4, "little")
            + (1).to_bytes(2, "little")  # PCM
            + (1).to_bytes(2, "little")  # 1 channel
            + (8000).to_bytes(4, "little")  # sample rate
            + (16000).to_bytes(4, "little")  # byte rate
            + (2).to_bytes(2, "little")  # block align
            + (16).to_bytes(2, "little")  # bits per sample
            + b"data" + (0).to_bytes(4, "little")  # empty data chunk
        )
        b64 = base64.b64encode(wav_data).decode()
        req = TTSRequest(text="Hello", language="es", speaker_wav=b64, speed=1.2)
        assert req.speaker_wav == b64
        assert req.speed == 1.2

    def test_tts_request_invalid_language(self):
        """Test TTSRequest with invalid language."""
        with pytest.raises(ValueError):
            TTSRequest(text="Hello", language="english")

    def test_tts_request_invalid_speed(self):
        """Test TTSRequest with invalid speed."""
        with pytest.raises(ValueError):
            TTSRequest(text="Hello", language="en", speed=5.0)
        with pytest.raises(ValueError):
            TTSRequest(text="Hello", language="en", speed=0.1)

    def test_tts_request_invalid_base64(self):
        """Test TTSRequest with invalid base64 speaker_wav."""
        with pytest.raises(ValueError):
            TTSRequest(text="Hello", language="en", speaker_wav="not-base64!")

    def test_tts_request_non_wav(self):
        """Test TTSRequest with non-WAV base64."""
        mp3_data = b"ID3" + b"\x00" * 100
        b64 = base64.b64encode(mp3_data).decode()
        with pytest.raises(ValueError):
            TTSRequest(text="Hello", language="en", speaker_wav=b64)


class TestIntegration:
    """Integration-level tests."""

    @patch("app.services.tts_service.TTS")
    def test_full_voice_cloning_workflow(self, mock_tts_class):
        """Test full voice cloning workflow."""
        mock_tts_class.side_effect = None

        profile = VoiceProfile(
            id="integration-voice-1",
            name="Integration Test Voice",
            description="Voice used in integration test",
            reference_audio_b64=_make_mock_wav_base64(),
        )
        save_voice(profile)

        # Mock the TTS service
        mock_tts_instance = MagicMock()
        mock_tts_instance.tts.return_value = [0.5] * 24000  # 1 second at 24kHz
        mock_tts_class.return_value = mock_tts_instance

        # Step 2: Synthesize with the voice
        from app.models.tts import TTSRequest
        request = TTSRequest(
            text="This is my cloned voice speaking",
            language="en",
            voice_id=profile.id,
            speed=1.0,
        )

        # This should attempt to use the stored voice
        from app.services.voice_service import synthesize_with_voice
        result = synthesize_with_voice(
            text="This is my cloned voice speaking",
            language="en",
            voice_id=profile.id,
            speed=1.0,
        )
        assert result is not None
        assert len(result.audio_base64) > 0
        assert result.duration_seconds > 0
        assert result.sample_rate == 24000
