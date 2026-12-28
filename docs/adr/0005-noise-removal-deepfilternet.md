# ADR 0005: Mild noise removal with DeepFilterNet3

Status: proposed (2026-12-28). Related: ADR 0004.

## Context

Users upload voice samples that are often recorded with background noise, for example WhatsApp voice messages or recordings in a car. Voices of our users can be breathy, weak or creaky, and a filter must not change them.

## Decision

The backend removes noise with DeepFilterNet3 (`deep-filter` 0.5.6), limited to 12 dB, before the sample goes to Mistral.

- It runs after trimming, on at most 25 s. Speech detection uses the unfiltered audio.
- It is its own process with no secrets, one thread and 20 s for all files.
- It is optional: if it fails for one file, or makes speech more than 6 dB quieter, the whole sample stays unfiltered. `VOICE_DENOISE=off` disables it.

## Why

The owner's earlier experience: it removes noise in WhatsApp and in-car recordings clearly.

A one-time measurement (22 healthy speakers, 51 speakers with voice disorders, artificial noise) showed:

- Audio quality on noisy samples gets clearly better.
- Clean voices and word recognition stay almost the same.
- **The voice does not get measurably closer to the speaker** (+0.007, we wanted +0.02). So a better clone is not proven.
- Without the 12 dB limit it changed some disordered voices a lot.

The measurement did not include real WhatsApp or in-car recordings. The test setup is not part of the repo (see pull request #448).

## Rejected

- **FFmpeg `afftdn`:** removed almost no noise or changed disordered voices more.

## Consequences

- `deep-filter` is a downloaded binary, pinned by version and checksum. The CVE scan does not see inside it.
- Building the image needs GitHub. The image grows by about 40 to 60 MB.
- Revisit with blind A/B clones (filter on and off) of real recordings. Remove the filter if "off" sounds as good or better.
