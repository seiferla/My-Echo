"""Tests for audio_prep and audio_decode: synthetic signals, encoded with PyAV."""
import asyncio
import io
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from unittest.mock import patch

import av
import numpy as np
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import audio_decode
import audio_prep
from testutils import MARKER

RATE = audio_prep.SAMPLE_RATE
# format: (container, codec)
CODECS = {
    "m4a": ("ipod", "aac"), "mp3": ("mp3", "libmp3lame"), "ogg": ("ogg", "libopus"),
    "flac": ("flac", "flac"), "mp4": ("mp4", "aac"),
}


def setUpModule():
    # The noise filter is off, except in TestDenoise.
    unittest.enterModuleContext(patch.dict(os.environ, {"VOICE_DENOISE": "off"}))


# --- Signals -------------------------------------------------------------------

def db(value: float) -> float:
    return 10 ** (value / 20)


def rms_dbfs(audio: np.ndarray) -> float:
    return float(10 * np.log10(np.mean(np.square(audio, dtype=np.float64))))


def speech(seconds: float, dbfs: float = -26, rate: int = RATE, pitch: int = 150) -> np.ndarray:
    """Speech-like: harmonics of `pitch` Hz with four "syllables" per second."""
    t = np.arange(int(seconds * rate)) / rate
    voice = sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 9))
    voice *= 0.3 + 0.7 * np.abs(np.sin(np.pi * 4 * t))
    return voice * db(dbfs) / np.sqrt(np.mean(voice ** 2))


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE))


def with_noise(audio: np.ndarray, dbfs: float = -70) -> np.ndarray:
    return audio + np.random.default_rng(7).normal(0, db(dbfs), audio.shape)


def recording(*parts: np.ndarray) -> np.ndarray:
    return with_noise(np.concatenate(parts))


# --- Files ----------------------------------------------------------------------

def write_wav(audio: np.ndarray, rate: int = RATE) -> bytes:
    """PCM16 WAV; a two-dimensional array gives several channels."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1 if audio.ndim == 1 else audio.shape[1])
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return buffer.getvalue()


def read_wav(data: bytes) -> tuple[int, int, int, np.ndarray]:
    """(channels, sample width, rate, samples as float)."""
    with wave.open(io.BytesIO(data), "rb") as wav:
        frames = wav.readframes(wav.getnframes())
        return wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), np.frombuffer(frames, "<i2") / 32767


def encode(audio: np.ndarray, fmt: str, rate: int = RATE, video: bool = False) -> bytes:
    """Mono signal as an audio file; with video=True there is a video track first."""
    if fmt == "wav":
        return write_wav(audio, rate)
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)[None, :]
    frame = av.AudioFrame.from_ndarray(pcm, format="s16", layout="mono")
    frame.sample_rate = rate
    buffer = io.BytesIO()
    container_format, codec = CODECS[fmt]
    with av.open(buffer, "w", format=container_format) as container:
        if video:
            picture = container.add_stream("mpeg4", rate=10)
            picture.codec_context.width = picture.codec_context.height = 64
        stream = container.add_stream(codec, rate=rate, layout="mono")
        if video:
            black = av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), np.uint8), format="rgb24")
            for packet in [*picture.encode(black), *picture.encode(None)]:
                container.mux(packet)
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            container.mux(packet)
    return buffer.getvalue()


def video_only() -> bytes:
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="mp4") as container:
        stream = container.add_stream("mpeg4", rate=10)
        stream.codec_context.width = stream.codec_context.height = 64
        black = av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), np.uint8), format="rgb24")
        for packet in [*stream.encode(black), *stream.encode(None)]:
            container.mux(packet)
    return buffer.getvalue()


def prepare(audio: np.ndarray) -> tuple[audio_prep.PreparedSample, np.ndarray]:
    sample = audio_prep.prepare_sync([write_wav(audio)])
    return sample, read_wav(sample.wav)[3]


# --- Tests ------------------------------------------------------------------------

class TestFormats(unittest.TestCase):
    def assert_prepared_wav(self, data: bytes, seconds: float = 5.0):
        sample = audio_prep.prepare_sync([data])

        channels, width, rate, audio = read_wav(sample.wav)
        self.assertEqual((channels, width, rate), (1, 2, RATE))
        self.assertAlmostEqual(len(audio) / rate, seconds, delta=0.2)
        self.assertAlmostEqual(sample.seconds, len(audio) / rate, places=3)
        self.assertAlmostEqual(sample.source_seconds, seconds, delta=0.2)

    def test_every_format_gives_pcm16_mono_24_khz(self):
        for fmt in ("wav", "m4a", "mp3", "ogg", "flac"):
            with self.subTest(fmt=fmt):
                self.assert_prepared_wav(encode(speech(5), fmt))

    def test_stereo_48_khz(self):
        mono = speech(5, rate=48_000)

        self.assert_prepared_wav(write_wav(np.stack([mono, mono], axis=1), 48_000))

    def test_a_video_file_gives_its_audio(self):
        self.assert_prepared_wav(encode(speech(5), "mp4", video=True))

    def test_garbage_in_the_middle_of_an_mp3_is_skipped(self):
        data = bytearray(encode(speech(8), "mp3"))
        middle = len(data) // 2
        data[middle:middle + 2000] = np.random.default_rng(3).bytes(2000)

        sample = audio_prep.prepare_sync([bytes(data)])

        self.assertGreater(sample.source_seconds, 6)

    def test_a_format_change_inside_the_file(self):
        """Two MP3 files in a row, the second with another sample rate."""
        data = encode(speech(3), "mp3") + encode(speech(3, rate=44_100), "mp3", 44_100)

        self.assertAlmostEqual(len(audio_prep.decode(data)) / RATE, 6, delta=0.3)

    def test_only_180_seconds_are_decoded(self):
        audio = audio_prep.decode(write_wav(speech(200, rate=8000), 8000))

        self.assertAlmostEqual(len(audio) / RATE, 180, delta=0.5)


class TestTrimming(unittest.TestCase):
    def test_silence_at_the_edges_is_cut_to_about_0_3_seconds(self):
        sample, audio = prepare(recording(silence(2), speech(4), silence(2)))

        self.assertAlmostEqual(sample.seconds, 4.6, delta=0.1)
        first_loud = np.argmax(np.abs(audio) > db(-30)) / RATE
        self.assertAlmostEqual(first_loud, 0.3, delta=0.05)

    def test_a_long_pause_is_shortened_to_0_6_seconds(self):
        sample, _ = prepare(recording(speech(3), silence(3), speech(3)))

        self.assertAlmostEqual(sample.seconds, 6.6, delta=0.1)

    def test_a_short_pause_keeps_its_length(self):
        sample, _ = prepare(recording(speech(3), silence(0.4), speech(3)))

        self.assertAlmostEqual(sample.seconds, 6.4, delta=0.02)

    def test_a_click_is_not_speech(self):
        click = np.full(RATE // 500, 0.5)  # 2 ms

        sample, _ = prepare(recording(click, silence(2), speech(4)))

        self.assertAlmostEqual(sample.seconds, 4.3, delta=0.1)


class TestLength(unittest.TestCase):
    def test_speech_without_pauses_is_cut_hard_at_25_seconds_with_a_fade_out(self):
        sample, audio = prepare(with_noise(speech(60)))

        self.assertEqual(sample.seconds, audio_prep.MAX_SECONDS)
        self.assertLessEqual(sample.speech_seconds, audio_prep.MAX_SECONDS)
        self.assertEqual(audio[-1], 0.0)

    def test_the_cut_is_in_the_last_long_pause(self):
        sample, _ = prepare(recording(speech(10), silence(3), speech(10), silence(3), speech(10)))

        # 10 + 0.6 + 10 + half of the second shortened pause
        self.assertAlmostEqual(sample.seconds, 20.9, delta=0.1)

    def test_a_short_pause_after_15_seconds_is_used_for_the_cut(self):
        sample, audio = prepare(recording(speech(21), silence(0.3), speech(10)))

        self.assertAlmostEqual(sample.seconds, 21.15, delta=0.05)
        self.assertEqual(audio[-1], 0.0)

    def test_a_pause_shorter_than_100_ms_is_not_used(self):
        signal = speech(31)
        gap = int(21.125 * RATE)  # in the middle of a syllable
        signal[gap:gap + RATE * 3 // 100] = 0  # 30 ms

        sample, _ = prepare(with_noise(signal))

        self.assertEqual(sample.seconds, audio_prep.MAX_SECONDS)

    def test_an_early_pause_does_not_make_the_sample_short(self):
        sample, _ = prepare(recording(speech(5), silence(3), speech(40)))

        self.assertEqual(sample.seconds, audio_prep.MAX_SECONDS)


class TestDetection(unittest.TestCase):
    def test_little_speech_in_a_long_quiet_recording(self):
        sample, _ = prepare(with_noise(np.concatenate([silence(5), speech(8), silence(167)]), -75))

        self.assertAlmostEqual(sample.seconds, 8.6, delta=0.2)

    def test_little_speech_in_a_long_noisy_recording_is_trimmed(self):
        sample, _ = prepare(with_noise(np.concatenate([silence(5), speech(8), silence(167)]), -55))

        self.assertGreater(sample.seconds, 8)
        self.assertLess(sample.seconds, 10)

    def test_hiss_is_not_speech(self):
        data = write_wav(with_noise(silence(10), -40))

        with self.assertRaises(audio_prep.SampleError) as caught:
            audio_prep.prepare_sync([data])

        self.assertEqual(caught.exception.code, "too_little_speech")


class TestLevel(unittest.TestCase):
    def assert_target_level(self, audio: np.ndarray):
        self.assertAlmostEqual(rms_dbfs(audio), -20, delta=1)
        self.assertLessEqual(20 * np.log10(np.max(np.abs(audio))), -1.4)

    def test_level_is_about_minus_20_dbfs(self):
        sample, audio = prepare(with_noise(speech(5, dbfs=-35)))

        self.assert_target_level(audio)
        self.assertAlmostEqual(sample.speech_dbfs + sample.gain_db, -20, places=1)

    def test_a_very_quiet_recording_is_found_and_raised(self):
        quiet = np.concatenate([silence(2), speech(5, dbfs=-50), silence(2)])

        sample, audio = prepare(with_noise(quiet, -75))

        self.assertAlmostEqual(sample.seconds, 5.6, delta=0.2)
        self.assertGreater(sample.gain_db, 25)
        self.assert_target_level(audio[int(0.3 * RATE):-int(0.3 * RATE)])

    def test_the_peak_limit_wins_over_the_target_level(self):
        signal = with_noise(speech(5, dbfs=-35))
        signal[RATE:RATE + 10] = 0.9

        sample, audio = prepare(signal)

        self.assertLess(sample.speech_dbfs + sample.gain_db, -22)
        self.assertAlmostEqual(20 * np.log10(np.max(np.abs(audio))), -1.5, delta=0.1)

    def test_the_gain_is_constant(self):
        data = write_wav(with_noise(speech(5)))

        audio = read_wav(audio_prep.prepare_sync([data]).wav)[3]
        highpassed = audio_prep.decode(data)

        self.assertEqual(len(audio), len(highpassed))
        self.assertGreater(np.corrcoef(audio, highpassed)[0, 1], 0.999)


class TestSnr(unittest.TestCase):
    def test_snr_of_known_noise(self):
        clean = np.concatenate([silence(1.5), speech(4), silence(1.5), speech(4), silence(1.5)])
        for snr in (10, 20):
            with self.subTest(snr=snr):
                sample, _ = prepare(with_noise(clean, -26 - snr))

                self.assertAlmostEqual(sample.snr_db, snr, delta=3)

    def test_no_snr_for_digital_silence(self):
        sample, _ = prepare(np.concatenate([silence(2), speech(4), silence(2)]))

        self.assertIsNone(sample.snr_db)


class TestRejectedSamples(unittest.TestCase):
    def assert_rejected(self, data: bytes, code: str):
        with self.assertRaises(audio_prep.SampleError) as caught:
            audio_prep.prepare_sync([data])
        self.assertEqual(caught.exception.code, code)
        self.assertTrue(caught.exception.message)

    def test_unreadable_files(self):
        files = {
            "garbage": np.random.default_rng(1).bytes(50_000),
            "text": b"this is not audio\n" * 100,
            "video without audio": video_only(),
            "header only": write_wav(np.zeros(0)),
        }
        for name, data in files.items():
            with self.subTest(name=name):
                self.assert_rejected(data, "unreadable_audio")

    def test_silence(self):
        self.assert_rejected(write_wav(silence(5)), "too_little_speech")

    def test_two_seconds_of_speech(self):
        self.assert_rejected(write_wav(recording(silence(1), speech(2), silence(1))), "too_little_speech")

    def test_a_file_shorter_than_one_frame(self):
        self.assert_rejected(write_wav(speech(0.01)), "too_little_speech")

    def test_nan_and_infinity_in_a_float_wav_become_silence(self):
        samples = np.full(RATE, np.nan, dtype="<f4")
        samples[::2] = np.inf
        header = struct.pack(
            "<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + samples.nbytes, b"WAVE", b"fmt ", 16,
            3, 1, RATE, RATE * 4, 4, 32, b"data", samples.nbytes,
        )

        self.assertTrue(np.isfinite(audio_prep.decode(header + samples.tobytes())).all())


class TestWhitelist(unittest.TestCase):
    """Playlists that point to a real, readable file: only the whitelists stop them."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.wav = self.write("other.wav", write_wav(speech(5)))

    def write(self, name: str, data: bytes) -> str:
        path = os.path.join(self.folder, name)
        with open(path, "wb") as file:
            file.write(data)
        return path

    def assert_blocked(self, name: str, text: str, unsafe: dict):
        path = self.write(name, text.encode())

        # Control: without the whitelist, FFmpeg really reads the other file through the playlist.
        with av.open(path, options=unsafe) as container:
            self.assertGreater(sum(f.samples for f in container.decode(audio=0)), 4 * RATE)
        with self.assertRaises(av.error.FFmpegError):
            av.open(path, options={**unsafe, **audio_decode.OPTIONS})
        data = text.encode()
        with self.assertRaises(audio_prep.SampleError) as caught:
            audio_prep.prepare_sync([data])
        self.assertEqual(caught.exception.code, "unreadable_audio")

    def test_m3u8(self):
        self.assert_blocked(
            "list.m3u8",
            f"#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\n{self.wav}\n#EXT-X-ENDLIST\n",
            {"allowed_extensions": "ALL", "allowed_segment_extensions": "ALL", "extension_picky": "0"},
        )

    def test_ffconcat(self):
        self.assert_blocked("list.txt", f"ffconcat version 1.0\nfile {self.wav}\n", {"safe": "0"})

    def test_other_protocols_are_blocked(self):
        with av.open(f"concat:{self.wav}") as container:
            self.assertEqual(container.format.name, "wav")
        with self.assertRaises(av.error.FFmpegError):
            av.open(f"concat:{self.wav}", options=audio_decode.OPTIONS)


class TestDecoderMain(unittest.TestCase):
    """audio_decode in this process (the other tests run it as its own process)."""

    def run_main(self, data: bytes) -> tuple[int, int]:
        """(exit code, number of samples written)."""
        with tempfile.NamedTemporaryFile() as file:
            file.write(data)
            file.flush()
            out = io.BytesIO()
            return audio_decode.main(file.name, out), len(out.getvalue()) // 4

    def test_readable_files(self):
        data = encode(speech(3), "mp3") + encode(speech(3, rate=44_100), "mp3", 44_100)

        code, samples = self.run_main(data)

        self.assertEqual(code, 0)
        self.assertAlmostEqual(samples / RATE, 6, delta=0.3)

    def test_broken_packets_and_long_files(self):
        data = bytearray(encode(speech(8), "mp3"))
        data[len(data) // 2:len(data) // 2 + 2000] = np.random.default_rng(3).bytes(2000)
        self.assertEqual(self.run_main(bytes(data))[0], 0)

        with patch.object(audio_decode, "MAX_DECODE_SECONDS", 2):
            self.assertAlmostEqual(self.run_main(write_wav(speech(5)))[1] / RATE, 2, delta=0.5)

    def test_broken_data_is_skipped_at_every_level(self):
        broken = av.error.InvalidDataError(1, "broken")

        class Packet:
            def __init__(self, result):
                self.result = result

            def decode(self):
                if isinstance(self.result, Exception):
                    raise self.result
                return [self.result]

        class Container:
            streams = type("Streams", (), {"audio": [None]})

            def demux(self, stream):
                yield Packet(broken)
                yield Packet("frame")
                raise broken

        self.assertEqual(list(audio_decode._frames(Container())), ["frame"])

    def test_unreadable_files(self):
        for name, data in {"garbage": b"no audio" * 100, "no audio": video_only(), "empty": write_wav(silence(0))}.items():
            with self.subTest(name=name):
                self.assertEqual(self.run_main(data), (audio_decode.EXIT_UNREADABLE, 0))


class TestDecoderProcess(unittest.TestCase):
    def run_script(self, code: str) -> None:
        """Replaces the decoder with another script and prepares a good file."""
        with tempfile.NamedTemporaryFile("w", suffix=".py") as script:
            script.write(code)
            script.flush()
            with patch.object(audio_prep, "_DECODER", script.name):
                audio_prep.prepare_sync([write_wav(speech(5))])

    def test_a_crash_of_the_decoder_means_unreadable(self):
        with self.assertLogs("myecho.audio", "WARNING") as logs, self.assertRaises(audio_prep.SampleError) as caught:
            self.run_script("import os, signal\nos.kill(os.getpid(), signal.SIGSEGV)")

        self.assertEqual(caught.exception.code, "unreadable_audio")
        self.assertIn("returncode=-11", logs.output[0])

    def test_any_other_exit_code_is_a_server_fault(self):
        with self.assertRaisesRegex(RuntimeError, "exit code 1"):
            self.run_script("import module_that_does_not_exist")

    def test_the_decoder_sees_no_secrets(self):
        with patch.dict(os.environ, {"DATABASE_URL": "secret"}):
            with self.assertRaisesRegex(RuntimeError, "exit code 7"):
                self.run_script("import os, sys\nsys.exit(8 if 'DATABASE_URL' in os.environ else 7)")

    def test_a_timeout_is_not_a_sample_error(self):
        data = write_wav(speech(5))
        with patch.object(audio_prep, "DECODE_TIMEOUT", 0.0001):
            with self.assertRaises(subprocess.TimeoutExpired):
                audio_prep.prepare_sync([data])

    def test_no_temp_files_are_left(self):
        good = write_wav(speech(5))
        with tempfile.TemporaryDirectory() as folder, patch.object(tempfile, "tempdir", folder):
            audio_prep.prepare_sync([good])
            with self.assertRaises(audio_prep.SampleError):
                audio_prep.prepare_sync([b"garbage"])
            with patch.object(audio_prep, "DECODE_TIMEOUT", 0.0001), self.assertRaises(subprocess.TimeoutExpired):
                audio_prep.prepare_sync([good])

            self.assertEqual(os.listdir(folder), [])


def pitch_of(audio: np.ndarray) -> float:
    """The strongest frequency in Hz."""
    return np.argmax(np.abs(np.fft.rfft(audio))) * RATE / len(audio)


class TestSeveralFiles(unittest.TestCase):
    def test_files_of_different_level_and_format_are_joined_at_the_same_level(self):
        files = [
            encode(with_noise(speech(12, dbfs=-40)), "m4a"),
            encode(with_noise(speech(12, dbfs=-15)), "mp3"),
            write_wav(with_noise(speech(12, dbfs=-28))),
        ]

        sample = audio_prep.prepare_sync(files)
        audio = read_wav(sample.wav)[3]

        self.assertEqual(sample.seconds, audio_prep.MAX_SECONDS)
        self.assertEqual(sample.files, 3)
        for part in np.split(audio, 3):
            self.assertAlmostEqual(rms_dbfs(part), -20, delta=1)
        self.assertLessEqual(20 * np.log10(np.max(np.abs(audio))), -1.49)

    def test_a_short_file_is_complete_and_the_others_share_the_rest_in_order(self):
        files = [write_wav(with_noise(speech(s, pitch=p))) for s, p in ((40, 250), (5, 150), (40, 350))]

        sample = audio_prep.prepare_sync(files)
        audio = read_wav(sample.wav)[3]

        self.assertEqual(sample.seconds, audio_prep.MAX_SECONDS)
        self.assertAlmostEqual(sample.source_seconds, 85)
        for start, end, pitch in ((0, 10, 250), (10, 15, 150), (15, 25, 350)):
            self.assertAlmostEqual(pitch_of(audio[start * RATE:end * RATE]), pitch, delta=5)

    def test_each_long_file_is_cut_at_a_pause_near_the_end_of_its_share(self):
        data = write_wav(recording(speech(9), silence(0.3), speech(10)))

        sample = audio_prep.prepare_sync([data, data])

        # Each share is 12.5 s; the pause at 9 s is in its last 40 %.
        self.assertAlmostEqual(sample.seconds, 2 * 9.15, delta=0.05)

    def test_shares(self):
        self.assertEqual(audio_prep._shares([2, 8, 100], 25), [2, 8, 15])
        self.assertEqual(audio_prep._shares([3, 4], 25), [3, 4])
        self.assertEqual(audio_prep._shares([100, 100, 100], 25), [8, 8, 8])
        self.assertEqual(audio_prep._shares([], 25), [])

    def test_no_clicks_at_the_joints(self):
        data = write_wav(with_noise(speech(4)))  # starts and ends inside speech

        audio = read_wav(audio_prep.prepare_sync([data, data]).wav)[3]

        self.assertEqual((audio[4 * RATE - 1], audio[4 * RATE]), (0.0, 0.0))

    def test_one_file_is_only_decoded_and_levelled(self):
        """No joint fade and no other change to the audio of a single file."""
        data = write_wav(with_noise(speech(5)))

        sample = audio_prep.prepare_sync([data])

        expected = audio_prep.decode(data).astype(np.float64) * 10 ** (sample.gain_db / 20)
        np.testing.assert_array_equal(read_wav(sample.wav)[3], np.round(expected * 32767) / 32767)

    def test_the_minimum_speech_counts_for_all_files_together(self):
        data = write_wav(recording(silence(0.5), speech(1), silence(0.5)))

        self.assertGreaterEqual(audio_prep.prepare_sync([data] * 5).speech_seconds, 3)
        with self.assertRaises(audio_prep.SampleError) as caught:
            audio_prep.prepare_sync([data] * 2)
        self.assertEqual(caught.exception.code, "too_little_speech")

    def test_a_file_without_speech_is_skipped(self):
        good, silent = write_wav(recording(speech(5))), write_wav(silence(5))

        sample = audio_prep.prepare_sync([silent, good, silent])

        self.assertEqual(sample.wav, audio_prep.prepare_sync([good]).wav)
        self.assertEqual((sample.files, sample.source_seconds), (3, 15))

    def test_only_files_without_speech(self):
        files = [write_wav(silence(5))] * 2

        with self.assertRaises(audio_prep.SampleError) as caught:
            audio_prep.prepare_sync(files)

        self.assertEqual(caught.exception.code, "too_little_speech")

    def test_the_message_says_which_file_cannot_be_read(self):
        good = write_wav(speech(5))
        for files, start in (([good, b"garbage"], "Datei 2 konnte"), ([b"garbage"], "Die Datei konnte")):
            with self.subTest(start=start), self.assertRaises(audio_prep.SampleError) as caught:
                audio_prep.prepare_sync(files)
            self.assertTrue(caught.exception.message.startswith(start), caught.exception.message)

    def test_the_snr_is_that_of_the_noisiest_file(self):
        clean = np.concatenate([silence(1.5), speech(4), silence(1.5)])
        quiet, noisy = write_wav(with_noise(clean, -56)), write_wav(with_noise(clean, -38))

        sample = audio_prep.prepare_sync([quiet, noisy, write_wav(clean)])

        self.assertAlmostEqual(sample.snr_db, 12, delta=3)


class TestSpan(unittest.TestCase):
    def setUp(self):
        self.exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        patcher = patch.object(audio_prep, "_tracer", provider.get_tracer("test"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_span_has_only_numbers(self):
        audio_prep.prepare_sync([write_wav(recording(silence(1), speech(4), silence(1)))])

        (span,) = self.exporter.get_finished_spans()
        self.assertEqual(span.name, "voice.prepare")
        self.assertEqual(
            set(span.attributes),
            {
                "audio.files", "audio.source_seconds", "audio.seconds", "audio.speech_seconds",
                "audio.snr_db", "audio.gain_db", "audio.denoised", "audio.denoise_seconds",
            },
        )
        self.assertTrue(all(type(v) in (int, float) for v in span.attributes.values()), dict(span.attributes))

    def test_a_missing_snr_is_left_out(self):
        audio_prep.prepare_sync([write_wav(np.concatenate([silence(1), speech(4), silence(1)]))])

        self.assertNotIn("audio.snr_db", self.exporter.get_finished_spans()[0].attributes)

    def test_an_error_is_not_recorded_in_the_span(self):
        with self.assertRaises(audio_prep.SampleError):
            audio_prep.prepare_sync([b"garbage"])

        (span,) = self.exporter.get_finished_spans()
        self.assertEqual((span.events, dict(span.attributes), span.status.description), ((), {}, None))


# Start of every fake filter: reads the input like deep-filter and, like it, returns 30 ms less.
FAKE_FILTER = f"""#!{sys.executable}
import array, os, signal, sys, time, wave
out, path = sys.argv[-2], sys.argv[-1]
with wave.open(path, "rb") as wav:
    samples = array.array("h", wav.readframes(wav.getnframes()))[:-1440]

def save(samples, rate=48000):
    os.makedirs(out, exist_ok=True)
    with wave.open(os.path.join(out, os.path.basename(path)), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(samples.tobytes())
"""


class TestDenoise(unittest.TestCase):
    """The noise filter is replaced by small scripts."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.data = write_wav(recording(silence(1), speech(4), silence(1)))
        self.unfiltered = audio_prep.prepare_sync([self.data])
        patcher = patch.dict(os.environ, {"VOICE_DENOISE": "on"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def filter_script(self, code: str) -> str:
        path = os.path.join(self.folder, "deep-filter")
        with open(path, "w") as file:
            file.write(FAKE_FILTER + code)
        os.chmod(path, 0o755)
        return path

    def run_filter(self, code: str, files: list[bytes] | None = None) -> audio_prep.PreparedSample:
        with patch.object(audio_prep, "_DEEP_FILTER", self.filter_script(code)):
            return audio_prep.prepare_sync(files or [self.data])

    def assert_unfiltered(self, sample: audio_prep.PreparedSample):
        self.assertFalse(sample.denoised)
        self.assertEqual(sample.wav, self.unfiltered.wav)

    def test_a_pass_through_filter_keeps_length_and_time(self):
        sample = self.run_filter("save(samples)")

        self.assertTrue(sample.denoised)
        self.assertGreater(sample.denoise_seconds, 0)
        audio, expected = read_wav(sample.wav)[3], read_wav(self.unfiltered.wav)[3]
        self.assertEqual(len(audio), len(expected))
        self.assertLess(np.max(np.abs(audio - expected)), 0.002)  # a shift by one sample would be larger

    def test_the_filtered_audio_is_used(self):
        sample = self.run_filter("save(array.array('h', (-x for x in samples)))")

        self.assertTrue(sample.denoised)
        audio, expected = read_wav(sample.wav)[3], read_wav(self.unfiltered.wav)[3]
        self.assertLess(np.max(np.abs(audio + expected)), 0.002)

    def test_every_failure_gives_the_unfiltered_sample(self):
        cases = {
            "exit 1": "sys.exit(1)",
            "crash": "os.kill(os.getpid(), signal.SIGSEGV)",
            "no output": "",
            "corrupt WAV": "save(samples)\nopen(os.path.join(out, os.path.basename(path)), 'wb').write(b'junk')",
            "wrong rate": "save(samples, 24000)",
            "short output": "save(samples[:len(samples) // 2])",
            "speech 20 dB quieter": "save(array.array('h', (x // 10 for x in samples)))",
        }
        for name, code in cases.items():
            with self.subTest(name=name), self.assertLogs("myecho.audio", "WARNING"):
                self.assert_unfiltered(self.run_filter(code))

    def test_a_missing_binary_gives_the_unfiltered_sample(self):
        with patch.object(audio_prep, "_DEEP_FILTER", os.path.join(self.folder, "missing")), \
                self.assertLogs("myecho.audio", "WARNING") as logs:
            self.assert_unfiltered(audio_prep.prepare_sync([self.data]))

        self.assertIn("error=FileNotFoundError", logs.output[0])

    def test_a_timeout_gives_the_unfiltered_sample(self):
        with patch.object(audio_prep, "DENOISE_TIMEOUT", 0.5), self.assertLogs("myecho.audio", "WARNING") as logs:
            self.assert_unfiltered(self.run_filter("time.sleep(10)"))

        self.assertIn("error=TimeoutExpired", logs.output[0])

    def test_one_failed_file_leaves_all_files_unfiltered(self):
        files = [self.data, self.data]
        with patch.dict(os.environ, {"VOICE_DENOISE": "off"}):
            expected = audio_prep.prepare_sync(files).wav

        with self.assertLogs("myecho.audio", "WARNING"):
            sample = self.run_filter(
                "if path.endswith('part2.wav'): sys.exit(1)\nsave(array.array('h', (-x for x in samples)))", files,
            )

        self.assertFalse(sample.denoised)
        self.assertEqual(sample.wav, expected)

    def test_off_never_starts_the_filter(self):
        marker = os.path.join(self.folder, "started")

        with patch.dict(os.environ, {"VOICE_DENOISE": "off"}):
            sample = self.run_filter(f"open({marker!r}, 'w')\nsave(samples)")

        self.assert_unfiltered(sample)
        self.assertEqual(sample.denoise_seconds, 0.0)
        self.assertFalse(os.path.exists(marker))

    def test_the_filter_sees_no_secrets(self):
        with patch.dict(os.environ, {"DATABASE_URL": "secret"}):
            sample = self.run_filter("if 'DATABASE_URL' in os.environ: sys.exit(1)\nsave(samples)")

        self.assertTrue(sample.denoised)

    def test_stderr_is_not_logged(self):
        with self.assertLogs("myecho.audio", "WARNING") as logs:
            self.run_filter(f"print({MARKER!r}, file=sys.stderr)\nsys.exit(2)")

        self.assertIn("returncode=2", logs.output[0])
        self.assertNotIn(MARKER, "".join(logs.output))

    def test_no_temp_files_are_left(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tempfile, "tempdir", folder):
            self.run_filter("save(samples)")
            with self.assertLogs("myecho.audio", "WARNING"):
                self.run_filter("save(samples)\nsys.exit(1)")

            self.assertEqual(os.listdir(folder), [])

    def test_up_and_down_sampling_is_exact(self):
        for length in (1000, 1001):
            with self.subTest(length=length):
                audio = np.random.default_rng(5).standard_normal(length)

                upsampled = audio_prep._upsample(audio)

                np.testing.assert_allclose(upsampled[::2], audio, atol=0.1)
                np.testing.assert_allclose(audio_prep._downsample(upsampled), audio, atol=1e-9)


class TestAsync(unittest.TestCase):
    def test_prepare_handles_one_sample_at_a_time(self):
        running, most = 0, 0

        def slow(files):
            nonlocal running, most
            running += 1
            most = max(most, running)
            time.sleep(0.05)
            running -= 1
            return files

        async def two():
            return await asyncio.gather(audio_prep.prepare([b"a"]), audio_prep.prepare([b"b"]))

        with patch.object(audio_prep, "prepare_sync", slow), \
                patch.object(audio_prep, "_semaphore", asyncio.Semaphore(1)):
            self.assertEqual(asyncio.run(two()), [[b"a"], [b"b"]])

        self.assertEqual(most, 1)


if __name__ == "__main__":
    unittest.main()
