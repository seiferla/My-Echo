# Noise removal benchmark

Question: should the backend remove noise from a voice sample before cloning, and if yes how?
Our users have voice disorders. A filter must not change the voice: breathy or creaky parts look like noise.

This folder is its own uv project. It is not part of the backend image or the backend tests.
It imports the production code (`backend/audio_prep.py`, `backend/audio_decode.py`), so it tests what runs.

## Decision rule

Written before the first results. Do not change it to get a wanted result.

A filter is recommended only if ALL hold, versus `none`, with paired differences per speaker and a
bootstrap 95 % interval over speakers:

1. Clean audio, sets A and B: median similarity (same clip) stays >= 0.95, and similarity to the other
   clip (A) does not drop by more than 0.01.
2. Noisy audio (5 and 10 dB): similarity improves by at least 0.02 and the interval excludes 0.
3. WER / CER does not get worse by more than 2 points on any SNR level.

If a filter fails 1 but passes 2 and 3, we also check "filter only if the pipeline's own `snr_db` is below
X". X is chosen on half of the speakers and checked on the other half.

If several filters pass, take the simpler one (`afftdn` needs no new program in the image).

How the rule is read (also fixed before the first results, see `rules.py`):

- The main numbers are measured after the production pipeline (trim and gain), because that is what
  Mistral would get. The filter-only numbers are shown next to it.
- Rule 2 uses "similarity to the other clip" for set A and "similarity to the same clip" for set B
  (set B has one sentence per recording). All of A 10 dB, A 5 dB and B 10 dB must pass.
- Rules 1 and 3 use the point estimate (mean over speakers, median for rule 1 part one).

Similarity is only a proxy. Whether the clone gets better is decided with real clones of the owner's voice.

## Run

```bash
cd scripts/audio-eval
uv run python download.py          # about 1.4 GB to ~/.cache/myecho-audio-eval
uv run pytest                      # tests of the maths
uv run python run.py --speakers 3  # smoke run
uv run python run.py               # full run, a second run only does what is missing
uv run python run.py --timing      # also measure the processing times again
```

The full run takes about 35 minutes on an Apple laptop with 4 worker processes.
Cached audio and numbers are in `~/.cache/myecho-audio-eval/work/v2`. Delete that folder after a change to
the filters or measures. `download.py` uses the Apple Silicon build of DeepFilterNet (macOS arm64 only).

Outputs: `results/report.md`, `results/summary.csv` (committed), `results/manifest.csv` (ignored),
listening examples in `~/.cache/myecho-audio-eval/listen/`.

## Variants

All start from the production decoder (70 Hz high-pass, mono 24 kHz). Filters get the full untrimmed audio.

| name | filter |
|---|---|
| `none` | nothing |
| `afftdn_mild` | FFmpeg `afftdn`, 6 dB, noise tracking on |
| `afftdn` | FFmpeg `afftdn`, 12 dB, noise tracking on |
| `dfn_mild` | DeepFilterNet3, `--atten-lim-db 12` |
| `dfn_full` | DeepFilterNet3, no limit |
| `dfn_prod` | added after the decision: production noise removal inside the pipeline |
| `afftdn_floor` | exploratory, added later: `afftdn`, 12 dB, noise floor measured in the clip |

`dfn_prod` was added after the decision: no extra filter, but the noise removal that is now built into
`backend/audio_prep.py` (DeepFilterNet3, 12 dB, after trimming, discarded if speech gets 6 dB quieter).
It only differs from `none` after the pipeline. The decision rule is unchanged.

`afftdn_floor` was added after a probe showed that noise tracking removes almost nothing (about 0 to 1 dB).
It was added before any quality number was seen.

## Test sets

Fixed seed (1234). Every clean clip is set to -26 dBFS speech level. Noise is mixed at the native rate;
the SNR uses the speech-active level of the clean signal.

- A, healthy: one 10-20 s clip per speaker; clean and 3 noises at 20, 10, 5 dB.
- B, disordered: every sentence recording; clean and one noise per speaker (rotating) at 20 and 10 dB.

## Speed choices (made after timing the steps, before any quality number was read)

- Whisper is the slowest step. It runs with beam size 1, no temperature fallback and float32 (int8 is
  2.5x slower on a Mac). For set A, words are recognised for clean and for **one noise type per speaker
  (rotating)** at 20, 10 and 5 dB, the same clips for every variant. All other measures use the full set.
- DNSMOS runs through CoreML restricted to the CPU on a Mac: same scores, about 10x faster.
- Every worker process uses one thread per model. One job is one clip in one condition.

## Limits

- The noise is mixed in, not recorded together with the voice. No reverb, no phone codec, no phone noise
  suppression. The noise files end at 8 kHz, so above 8 kHz the noisy clips of set B are clean.
- DNSMOS and Whisper were not made for disordered voices. Read them only as difference to `none`.
- The disordered recordings are short studio sentences (2-4 s), older and not from our users.

## Data and models

| what | source | license |
|---|---|---|
| Multilingual LibriSpeech, German "1 hours" split (healthy speech) | https://huggingface.co/datasets/facebook/multilingual_librispeech (Pratap et al. 2020, from LibriVox) | CC BY 4.0 |
| Saarbruecken Voice Database (disordered voices) | https://zenodo.org/records/16874898 (Pützer and Barry, Saarland University) | CC BY 4.0 |
| DEMAND noise: STRAFFIC, PCAFETER, DLIVING | https://zenodo.org/records/1227121 (Thiemann, Ito, Vincent) | CC BY 4.0 |
| DeepFilterNet3 binary 0.5.6 | https://github.com/Rikorose/DeepFilterNet (Schröter et al.) | MIT or Apache 2.0 |
| ECAPA-TDNN speaker model | https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb | Apache 2.0 |
| Whisper small (faster-whisper) | https://huggingface.co/Systran/faster-whisper-small | MIT |
| DNSMOS P.835 | https://github.com/microsoft/DNS-Challenge | code MIT, data CC BY 4.0 |

The downloaded files are untrusted data: zip files are read in memory, checkpoints are loaded with
`weights_only=True`, and no `hyperparams.yaml` is executed.
