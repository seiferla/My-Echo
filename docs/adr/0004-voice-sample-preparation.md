# ADR 0004: Prepare the voice sample in the backend

Status: proposed (2026-12-23). Related: ADR 0003, goal G3.

## Context

`POST /voice` sent the uploaded file unchanged to Mistral. This fails or gives a weak clone:

- Mistral accepts only MP3 or WAV, but phones record m4a.
- Reference audio is capped at 30 s.
- Long pauses and a low level hurt the clone.

Voices of our users can be breathy, weak or creaky. The clone must keep this timbre.

## Decision

A user can upload 1 to 5 audio files for one voice (10 MB each, 25 MB together). Mistral takes exactly one sample, so the backend joins them.

`backend/audio_prep.py` prepares every file in memory before it goes to Mistral:

1. `backend/audio_decode.py` decodes the first audio track (also from a video) with PyAV to mono 24 kHz, with a 70 Hz high-pass, at most 180 s. Only an allow-list of formats and local files are read, so a playlist cannot make FFmpeg open other files.
   It runs as its own process with an empty environment: PyAV parses untrusted files in C code, and a crash or hang must not take the backend down.
2. Speech is found by level: the threshold lies between the 10th percentile (noise) and the 99th (speech). A signal that varies less than 6 dB, like hiss, has no speech.
3. Silence at the edges is trimmed and long pauses are shortened to 0.6 s.
4. The result is at most 25 s. Every file gets an equal share; what a short file does not use goes to the others. A longer file is cut in the middle of the last pause (100 ms or more) in the last 40 % of its share, else at the end of its share (one file: between 15 s and 25 s).
5. Mild noise removal with DeepFilterNet3 (`deep-filter` 0.5.6, at most 12 dB), see [ADR 0005](0005-noise-removal-deepfilternet.md). Detection, trimming and the `snr_db` value use the unfiltered audio.
6. One constant gain per file sets its speech to about -20 dBFS (peak at most -1.5 dBFS), because recordings have different levels.
7. The files are joined in the chosen order, with a 10 ms fade at the joints. The result needs at least 3 s of speech. A file without any speech is left out.
8. Mistral gets a WAV file named `sample.wav`. The user's filenames are not sent.

A bad sample (also one that crashes the decoder) gives HTTP 422 with a German message (with several files it names the number of the unreadable one), a server fault gives 503. In both cases the old voice stays. One request is prepared at a time, so speech streaming keeps its CPU.

## Why

- The 30 s cap and MP3/WAV only: https://docs.mistral.ai/studio/audio/text-to-speech/voice-cloning
- 3 to 25 s of reference audio work best: https://arxiv.org/html/2603.25551 (section 3.1)

## Rejected

- **Compressor or `loudnorm` in dynamic mode:** they change the level inside words and so change the voice.
- **Hosted audio services:** the samples are health data and must not go to another company.
- **Storing the audio:** not needed. We keep only the `voice_id`.
- **ffmpeg from apt:** made the Docker image about 675 MB larger (415 MB to 1.09 GB). With the PyAV and numpy wheels it grows by about 180 MB (415 MB to 598 MB).
- **Decoding inside the backend process:** one broken file could crash the server.

## Consequences

- PyAV and numpy are new dependencies. PyAV brings its own FFmpeg libraries: the CVE scan of Debian packages does not see them, so we must keep PyAV up to date.
- The raw upload is on disk for a moment (temp file, deleted after decoding), and so is the trimmed audio for the noise filter.
- Several files are decoded one after the other, so the upload takes longer.
- The thresholds (speech detection, pause length, level) are **not validated on real disordered voices yet**. Very weak or breathy speech near the noise level can be cut or rejected.
- Speech detection works on levels only: changing noise (traffic, a TV) counts as speech, and a very noisy recording (below about 3 dB signal-to-noise in a synthetic test) is rejected.
