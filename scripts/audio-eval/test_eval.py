"""Tests for the maths that can be wrong without an error. Run: uv run pytest"""
import struct

import numpy as np
import pytest

import data
import filters
import metrics
import rules


def tone(seconds=2.0, rate=16_000, seed=0):
    t = np.arange(int(seconds * rate)) / rate
    signal = np.sin(2 * np.pi * 150 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t))
    signal += 0.05 * np.random.default_rng(seed).standard_normal(len(t))
    signal[:rate // 2] = 0  # a pause: it must not count for the speech level
    return signal.astype(np.float32)


@pytest.mark.parametrize("snr", [20, 5])
def test_mix_uses_the_speech_level_of_the_clean_signal(snr):
    clean = tone()
    noise = np.random.default_rng(1).standard_normal(len(clean)).astype(np.float32)
    added = data.mix(clean, noise, snr, 16_000) - clean
    speech_db = 10 * np.log10(np.mean(clean[8000:] ** 2))
    noise_db = 10 * np.log10(np.mean(added ** 2))
    assert speech_db - noise_db == pytest.approx(snr, abs=0.6)


def test_delay_and_compensate():
    signal = np.random.default_rng(2).standard_normal(24_000)
    late = np.concatenate([np.zeros(600), signal])
    assert filters.delay(signal, late) == 600
    np.testing.assert_allclose(filters.compensate(late, 600, len(signal)), signal)
    assert filters.delay(signal, filters.compensate(late, 600, len(signal))) == 0


@pytest.mark.parametrize("variant", filters.VARIANTS)
def test_filters_keep_length_and_time(variant):
    """On real speech: DeepFilterNet removes synthetic tones, so they cannot show the delay."""
    if not data.ROOT.joinpath("mls").exists() or not filters.DEEP_FILTER.exists():
        pytest.skip("run download.py first")
    clip = data.load_healthy()[0]
    audio = filters.decode(clip.audio[:5 * clip.rate], clip.rate)
    out = filters.apply(variant, audio)
    assert len(out) == len(audio)
    assert abs(filters.delay(audio, out)) <= 1


def test_pipeline_uses_the_noise_removal_only_on_request():
    if not data.ROOT.joinpath("mls").exists() or not filters.DEEP_FILTER.exists():
        pytest.skip("run download.py first")
    clip = data.load_healthy()[0]
    audio = filters.decode(clip.audio[:5 * clip.rate], clip.rate)
    off, sample_off = filters.pipeline(audio)
    on, sample_on = filters.pipeline(audio, denoise=True)
    assert (sample_off.denoised, sample_on.denoised) == (False, True)
    assert len(on) == len(off)
    assert abs(filters.delay(off, on)) <= 1


def nsp(rate, samples, sda_size=None):
    header = b"Jan 13 09:41:27 2000" + struct.pack("<III", rate, len(samples), 0)
    body = np.asarray(samples, dtype="<i2").tobytes()
    chunks = b"HEDR" + struct.pack("<I", len(header)) + header
    chunks += b"SDA_" + struct.pack("<I", len(body) if sda_size is None else sda_size) + body
    return b"FORMDS16" + struct.pack("<I", len(chunks)) + chunks


def test_parse_nsp():
    audio, rate = data.parse_nsp(nsp(50_000, [0, 16384, -32768]))
    assert rate == 50_000
    np.testing.assert_allclose(audio, [0, 0.5, -1])


@pytest.mark.parametrize("broken", [b"", b"RIFF" * 8, nsp(50_000, [1, 2], sda_size=1000), nsp(5, [1])])
def test_parse_nsp_rejects_broken_files(broken):
    with pytest.raises(ValueError):
        data.parse_nsp(broken)


def test_wer_normalisation():
    assert metrics.normalise(" Guten Morgen, wie geht's  Ihnen? Straße") == "guten morgen wie geht s ihnen strasse"
    assert metrics.error_rate("guten morgen wie geht es ihnen", "Guten Morgen, wie geht es Ihnen?") == 0
    assert metrics.error_rate("a b c d", "a x c") == 50
    assert metrics.error_rate("abcd", "abed", characters=True) == 25


def make_rows(clean_drop=0.0, noisy_gain=0.05, error=0.0, speakers=8):
    rows = []
    for set_, levels in rules.LEVELS.items():
        for number in range(speakers):
            for level in levels:
                for variant in ("none", "x"):
                    on = variant == "x"
                    noisy = level in (5, 10)
                    base = 0.6 if noisy else 1.0
                    change = noisy_gain if noisy else -clean_drop
                    rows.append({"set": set_, "speaker": str(number), "item": f"{set_}_{number}",
                                 "condition": str(level), "level": level, "variant": variant, "stage": "pipeline",
                                 "sim_same": base + on * change, "sim_other": base * 0.8 + on * change,
                                 "error": 10.0 + on * error, "snr_db": {"clean": 45, 20: 25, 10: 15, 5: 10}[level]})
    return rows


def passed(rows):
    result = rules.decide(rows, "x")
    return tuple(result[rule][0] for rule in (1, 2, 3))


def test_decision_rule():
    assert passed(make_rows()) == (True, True, True)
    assert passed(make_rows(clean_drop=0.02)) == (False, True, True)
    assert passed(make_rows(noisy_gain=0.01)) == (True, False, True)
    assert passed(make_rows(error=2.5)) == (True, True, False)


def test_gate_uses_the_filter_only_below_the_threshold():
    rows = make_rows(clean_drop=0.02)
    assert passed(rules.gate(rows, "x", 20)) == (True, True, True)
    threshold = rules.choose_threshold(rows, "x")
    assert 15 < threshold <= 44


def test_recall_and_false_alarm():
    truth = np.array([True, True, False, False])
    assert metrics.recall_false_alarm(truth, np.array([True, False, True, False])) == (0.5, 0.5)
