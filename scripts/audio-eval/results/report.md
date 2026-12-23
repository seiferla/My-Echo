# Noise removal before voice cloning: benchmark report

Set A: 22 healthy speakers. Set B: 54 recordings of 51 speakers with voice disorders. 382 clip conditions.

<!-- findings: written by hand, kept by report.py -->
> **Note (2026-12-23):** the owner decided to add a mild DeepFilterNet3 anyway, from experience with WhatsApp and
> in-car recordings that this benchmark does not cover (see ADR 0004). The variant `dfn_prod` was added after
> that decision. The decision rule and its result below are unchanged.

## Answer: do not add a noise filter

Keep the backend as it is (70 Hz high-pass and one gain). No variant passes the decision rule.

- **No filter makes noisy samples more like the speaker.** Rule 2 fails for all. The best gain is +0.007
  (`dfn_mild`, healthy) and +0.000 (disordered); 0.02 was required.
- **Noise costs little in this measure.** Healthy similarity to another clip: 0.81 clean, 0.76 at 10 dB,
  0.73 at 5 dB. Same speaker is 0.82 (median), a different speaker 0.14.
- **`dfn_mild` is the closest.** It passes rules 1 and 3 and fails only rule 2.
- **`dfn_full` can change a disordered voice a lot** (lowest 0.80 on clean audio) and makes WER worse on
  healthy speech (+7.8 points at 5 dB).
- **`afftdn` as specified removes almost no noise** (noise tracking), but still changes clean disordered
  voices: -0.075 at 12 dB, compared with -0.012 for healthy voices. 47 of 54 recordings fall below 0.95.
  The exploratory `afftdn_floor` removes some noise and is worse.

## Results that contradict each other

- DNSMOS, SI-SDR and spectral distance say DeepFilterNet helps (at 10 dB: OVRL +0.55 for `dfn_mild`,
  +0.88 for `dfn_full`; SI-SDR about +6 dB). Speaker similarity says it does not.
- Words: `dfn_full` is worse on healthy speech; `dfn_mild` looks better on disordered speech at 10 dB
  (CER -3.1), but the interval includes 0.

## Speech detection (first check on real disordered voices)

- Clean: 1 real failure in 54 recordings. **Recording 921 (speaker 1513, Dysarthrophonie):** no pause at
  all and only 9 dB between quiet and loud frames, so the 10th percentile is already speech. The weaker end
  ("wie geht es Ihnen") is cut; CER after the pipeline is 50 %. With 1 s of quiet at both ends nothing is lost.
- **Recording 2329 (speaker 2463)** is listed as an outlier but is not a failure: a long pause is shortened
  (CER 0, no voiced audio lost).
- With noise, frame recall drops (0.58 for healthy at 5 dB). The 0.3 s padding saves most of it: the trimming
  really removes 2.6 % of the clean speech on average (max 15 %), disordered at 10 dB 1.9 % (max 23 %).
- Idea, **not tested**: use DeepFilterNet only to find the speech and send the unfiltered audio.

## `snr_db` is not a noise measure for these voices

It separates clean and noisy healthy clips perfectly, but not disordered ones: clean disordered recordings
have a median of 19 dB and a minimum of 5 dB (short sentences with little pause). Do not use it as a gate or
as a "too noisy" warning without more data. No gate was evaluated, because no filter qualified for it.

## What is weak or unsure

- The speaker model (ECAPA) was trained with noisy data. It may ignore noise and so give denoising too little
  credit. It also does not tell us what Mistral does. Real clones of the owner's voice must decide.
- Noise is mixed in; no reverb, phone codec or phone noise suppression. 22 healthy speakers. Disordered
  clips are 2-4 s studio sentences, and speaker similarity on short clips is less stable.
- WER for set A uses one noise type per speaker. Healthy WER is high without any filter (mean 15.8 %,
  median 8.3 %).
- Filters got 24 kHz audio (the production decoder), so DeepFilterNet did not see anything above 12 kHz.
- `afftdn_floor` was added after a filter probe, before any quality number was seen.
<!-- end findings -->

## Scale of the speaker similarity (healthy, clean)

| pairs | n | min | p5 | median | p95 | max |
|---|---|---|---|---|---|---|
| same speaker | 22 | 0.63 | 0.67 | 0.82 | 0.92 | 0.94 |
| different speaker | 462 | -0.09 | -0.02 | 0.14 | 0.33 | 0.54 |

## Decision rule

`dfn_prod` was added after the decision: the noise removal as built into `audio_prep.py` (after trimming, at most 12 dB). It was used in 381 of 382 clip conditions; the speech level guard discarded the result in 1, other failures or no speech: 0. Its "filter only" numbers below equal `none`.

| variant | rule 1 clean | rule 2 noisy | rule 3 words | rule 1 (filter only) | rule 2 (filter only) | recommended |
|---|---|---|---|---|---|---|
| afftdn_mild | pass | FAIL | FAIL | pass | FAIL | no |
| afftdn | FAIL | FAIL | FAIL | FAIL | FAIL | no |
| dfn_mild | pass | FAIL | pass | pass | FAIL | no |
| dfn_full | pass | FAIL | FAIL | pass | FAIL | no |
| afftdn_floor | FAIL | FAIL | pass | FAIL | FAIL | no |
| dfn_prod | pass | FAIL | pass | - | - | no |

**afftdn_mild** (pipeline)

- rule 1: A clean: median similarity to same clip 0.992 (>= 0.95) ok
- rule 1: B clean: median similarity to same clip 0.972 (>= 0.95) ok
- rule 1: A clean: similarity to other clip -0.005 (>= -0.010) ok
- rule 2: A 10 dB: sim_other -0.006 [-0.013, +0.001] (>= +0.020, interval above 0) FAIL
- rule 2: A 5 dB: sim_other -0.004 [-0.009, +0.002] (>= +0.020, interval above 0) FAIL
- rule 2: B 10 dB: sim_same -0.014 [-0.018, -0.010] (>= +0.020, interval above 0) FAIL
- rule 3: A clean: WER +0.5 points (<= +2.0) ok
- rule 3: A 20: WER -0.9 points (<= +2.0) ok
- rule 3: A 10: WER +0.2 points (<= +2.0) ok
- rule 3: A 5: WER +1.0 points (<= +2.0) ok
- rule 3: B clean: CER +0.1 points (<= +2.0) ok
- rule 3: B 20: CER +2.1 points (<= +2.0) FAIL
- rule 3: B 10: CER -0.7 points (<= +2.0) ok

**afftdn** (pipeline)

- rule 1: A clean: median similarity to same clip 0.983 (>= 0.95) ok
- rule 1: B clean: median similarity to same clip 0.926 (>= 0.95) FAIL
- rule 1: A clean: similarity to other clip -0.012 (>= -0.010) FAIL
- rule 2: A 10 dB: sim_other -0.010 [-0.020, +0.001] (>= +0.020, interval above 0) FAIL
- rule 2: A 5 dB: sim_other -0.006 [-0.013, +0.002] (>= +0.020, interval above 0) FAIL
- rule 2: B 10 dB: sim_same -0.035 [-0.042, -0.028] (>= +0.020, interval above 0) FAIL
- rule 3: A clean: WER +0.8 points (<= +2.0) ok
- rule 3: A 20: WER +0.1 points (<= +2.0) ok
- rule 3: A 10: WER +0.7 points (<= +2.0) ok
- rule 3: A 5: WER +0.5 points (<= +2.0) ok
- rule 3: B clean: CER +2.0 points (<= +2.0) ok
- rule 3: B 20: CER +2.5 points (<= +2.0) FAIL
- rule 3: B 10: CER +0.1 points (<= +2.0) ok

**dfn_mild** (pipeline)

- rule 1: A clean: median similarity to same clip 0.997 (>= 0.95) ok
- rule 1: B clean: median similarity to same clip 0.994 (>= 0.95) ok
- rule 1: A clean: similarity to other clip -0.001 (>= -0.010) ok
- rule 2: A 10 dB: sim_other +0.006 [-0.001, +0.012] (>= +0.020, interval above 0) FAIL
- rule 2: A 5 dB: sim_other +0.007 [-0.001, +0.015] (>= +0.020, interval above 0) FAIL
- rule 2: B 10 dB: sim_same +0.000 [-0.007, +0.007] (>= +0.020, interval above 0) FAIL
- rule 3: A clean: WER +0.6 points (<= +2.0) ok
- rule 3: A 20: WER -0.2 points (<= +2.0) ok
- rule 3: A 10: WER -0.9 points (<= +2.0) ok
- rule 3: A 5: WER -0.7 points (<= +2.0) ok
- rule 3: B clean: CER -0.1 points (<= +2.0) ok
- rule 3: B 20: CER +0.1 points (<= +2.0) ok
- rule 3: B 10: CER -3.1 points (<= +2.0) ok

**dfn_full** (pipeline)

- rule 1: A clean: median similarity to same clip 0.996 (>= 0.95) ok
- rule 1: B clean: median similarity to same clip 0.988 (>= 0.95) ok
- rule 1: A clean: similarity to other clip -0.003 (>= -0.010) ok
- rule 2: A 10 dB: sim_other -0.010 [-0.026, +0.006] (>= +0.020, interval above 0) FAIL
- rule 2: A 5 dB: sim_other -0.024 [-0.043, -0.004] (>= +0.020, interval above 0) FAIL
- rule 2: B 10 dB: sim_same -0.061 [-0.084, -0.043] (>= +0.020, interval above 0) FAIL
- rule 3: A clean: WER +0.9 points (<= +2.0) ok
- rule 3: A 20: WER -0.1 points (<= +2.0) ok
- rule 3: A 10: WER +3.0 points (<= +2.0) FAIL
- rule 3: A 5: WER +7.8 points (<= +2.0) FAIL
- rule 3: B clean: CER +0.6 points (<= +2.0) ok
- rule 3: B 20: CER +0.1 points (<= +2.0) ok
- rule 3: B 10: CER +2.7 points (<= +2.0) FAIL

**afftdn_floor** (pipeline)

- rule 1: A clean: median similarity to same clip 0.990 (>= 0.95) ok
- rule 1: B clean: median similarity to same clip 0.919 (>= 0.95) FAIL
- rule 1: A clean: similarity to other clip -0.008 (>= -0.010) ok
- rule 2: A 10 dB: sim_other -0.051 [-0.067, -0.032] (>= +0.020, interval above 0) FAIL
- rule 2: A 5 dB: sim_other -0.053 [-0.072, -0.033] (>= +0.020, interval above 0) FAIL
- rule 2: B 10 dB: sim_same -0.065 [-0.074, -0.055] (>= +0.020, interval above 0) FAIL
- rule 3: A clean: WER +0.8 points (<= +2.0) ok
- rule 3: A 20: WER -0.1 points (<= +2.0) ok
- rule 3: A 10: WER +1.6 points (<= +2.0) ok
- rule 3: A 5: WER +1.4 points (<= +2.0) ok
- rule 3: B clean: CER +0.8 points (<= +2.0) ok
- rule 3: B 20: CER +0.9 points (<= +2.0) ok
- rule 3: B 10: CER +0.3 points (<= +2.0) ok

**dfn_prod** (pipeline)

- rule 1: A clean: median similarity to same clip 0.997 (>= 0.95) ok
- rule 1: B clean: median similarity to same clip 0.994 (>= 0.95) ok
- rule 1: A clean: similarity to other clip -0.002 (>= -0.010) ok
- rule 2: A 10 dB: sim_other +0.006 [-0.001, +0.012] (>= +0.020, interval above 0) FAIL
- rule 2: A 5 dB: sim_other +0.007 [-0.000, +0.015] (>= +0.020, interval above 0) FAIL
- rule 2: B 10 dB: sim_same -0.002 [-0.008, +0.004] (>= +0.020, interval above 0) FAIL
- rule 3: A clean: WER +0.6 points (<= +2.0) ok
- rule 3: A 20: WER -0.4 points (<= +2.0) ok
- rule 3: A 10: WER +1.4 points (<= +2.0) ok
- rule 3: A 5: WER +1.5 points (<= +2.0) ok
- rule 3: B clean: CER +0.5 points (<= +2.0) ok
- rule 3: B 20: CER +0.5 points (<= +2.0) ok
- rule 3: B 10: CER -1.4 points (<= +2.0) ok

### Gated filters (only for filters that fail rule 1 and pass 2 and 3)

No filter is in that case, so no gate was evaluated.

## Clean audio: how much single voices change

| set | variant | clips below 0.95 | below 0.90 | lowest | lowest clip |
|---|---|---|---|---|---|
| A | afftdn_mild | 0/22 | 0 | 0.97 | 2034 |
| A | afftdn | 1/22 | 0 | 0.93 | 2034 |
| A | dfn_mild | 1/22 | 1 | 0.89 | 11870 |
| A | dfn_full | 1/22 | 1 | 0.89 | 11870 |
| A | afftdn_floor | 1/22 | 0 | 0.93 | 2034 |
| A | dfn_prod | 1/22 | 1 | 0.89 | 11870 |
| B | afftdn_mild | 0/54 | 0 | 0.95 | 1603 |
| B | afftdn | 47/54 | 6 | 0.87 | 1603 |
| B | dfn_mild | 1/54 | 0 | 0.93 | 921 |
| B | dfn_full | 7/54 | 2 | 0.80 | 1467 |
| B | afftdn_floor | 50/54 | 11 | 0.84 | 1603 |
| B | dfn_prod | 0/54 | 0 | 0.96 | 719 |

## Paired differences against `none` (pipeline)

Mean over speakers with bootstrap 95 % interval.

| set | SNR dB | variant | n | similarity (A: other, B: same) | WER / CER points | DNSMOS OVRL |
|---|---|---|---|---|---|---|
| A | clean | afftdn_mild | 22 | -0.005 [-0.007, -0.001] | +0.5 [-0.5, +1.7] | +0.02 [+0.00, +0.06] |
| A | clean | afftdn | 22 | -0.012 [-0.017, -0.007] | +0.8 [-0.3, +2.2] | +0.02 [-0.01, +0.05] |
| A | clean | dfn_mild | 22 | -0.001 [-0.004, +0.001] | +0.6 [-0.4, +1.8] | -0.05 [-0.11, +0.02] |
| A | clean | dfn_full | 22 | -0.003 [-0.005, -0.000] | +0.9 [-0.1, +2.3] | -0.03 [-0.10, +0.05] |
| A | clean | afftdn_floor | 22 | -0.008 [-0.012, -0.004] | +0.8 [+0.0, +1.9] | +0.03 [+0.01, +0.07] |
| A | clean | dfn_prod | 22 | -0.002 [-0.004, +0.000] | +0.6 [-0.1, +1.6] | -0.07 [-0.13, -0.01] |
| A | 20 | afftdn_mild | 22 | -0.010 [-0.017, -0.003] | -0.9 [-2.2, +0.2] | +0.02 [+0.01, +0.04] |
| A | 20 | afftdn | 22 | -0.019 [-0.029, -0.008] | +0.1 [-1.1, +1.0] | +0.02 [+0.01, +0.05] |
| A | 20 | dfn_mild | 22 | +0.005 [+0.001, +0.009] | -0.2 [-0.9, +0.5] | +0.26 [+0.22, +0.30] |
| A | 20 | dfn_full | 22 | +0.002 [-0.006, +0.011] | -0.1 [-1.2, +0.9] | +0.41 [+0.37, +0.46] |
| A | 20 | afftdn_floor | 22 | -0.039 [-0.053, -0.025] | -0.1 [-1.3, +1.0] | +0.01 [-0.02, +0.04] |
| A | 20 | dfn_prod | 22 | +0.005 [+0.001, +0.009] | -0.4 [-0.9, +0.0] | +0.27 [+0.23, +0.31] |
| A | 10 | afftdn_mild | 22 | -0.006 [-0.013, +0.001] | +0.2 [-0.3, +0.9] | +0.05 [+0.04, +0.07] |
| A | 10 | afftdn | 22 | -0.010 [-0.020, +0.001] | +0.7 [-0.8, +2.4] | +0.06 [+0.05, +0.08] |
| A | 10 | dfn_mild | 22 | +0.006 [-0.001, +0.012] | -0.9 [-3.1, +1.4] | +0.55 [+0.49, +0.61] |
| A | 10 | dfn_full | 22 | -0.010 [-0.026, +0.006] | +3.0 [+0.2, +6.1] | +0.88 [+0.79, +0.97] |
| A | 10 | afftdn_floor | 22 | -0.051 [-0.067, -0.032] | +1.6 [-0.7, +4.2] | +0.22 [+0.18, +0.27] |
| A | 10 | dfn_prod | 22 | +0.006 [-0.001, +0.012] | +1.4 [-0.8, +3.8] | +0.56 [+0.50, +0.63] |
| A | 5 | afftdn_mild | 22 | -0.004 [-0.009, +0.002] | +1.0 [+0.0, +2.3] | +0.04 [+0.02, +0.06] |
| A | 5 | afftdn | 22 | -0.006 [-0.013, +0.002] | +0.5 [-1.5, +2.2] | +0.04 [+0.03, +0.06] |
| A | 5 | dfn_mild | 22 | +0.007 [-0.001, +0.015] | -0.7 [-2.6, +1.1] | +0.82 [+0.73, +0.92] |
| A | 5 | dfn_full | 22 | -0.024 [-0.043, -0.004] | +7.8 [+3.2, +12.6] | +1.24 [+1.12, +1.36] |
| A | 5 | afftdn_floor | 22 | -0.053 [-0.072, -0.033] | +1.4 [-1.1, +4.0] | +0.30 [+0.24, +0.36] |
| A | 5 | dfn_prod | 22 | +0.007 [-0.000, +0.015] | +1.5 [+0.0, +3.1] | +0.83 [+0.74, +0.92] |
| B | clean | afftdn_mild | 51 | -0.028 [-0.030, -0.026] | +0.1 [-1.2, +1.2] | -0.01 [-0.02, +0.01] |
| B | clean | afftdn | 51 | -0.075 [-0.080, -0.070] | +2.0 [-0.2, +4.6] | -0.00 [-0.02, +0.01] |
| B | clean | dfn_mild | 51 | -0.008 [-0.011, -0.007] | -0.1 [-0.3, +0.0] | -0.00 [-0.03, +0.04] |
| B | clean | dfn_full | 51 | -0.022 [-0.033, -0.014] | +0.6 [-0.2, +1.6] | +0.02 [-0.01, +0.07] |
| B | clean | afftdn_floor | 51 | -0.084 [-0.091, -0.077] | +0.8 [-1.4, +3.1] | -0.02 [-0.04, +0.00] |
| B | clean | dfn_prod | 51 | -0.008 [-0.010, -0.006] | +0.5 [-0.2, +1.6] | -0.00 [-0.04, +0.04] |
| B | 20 | afftdn_mild | 51 | -0.021 [-0.024, -0.018] | +2.1 [+0.3, +4.4] | +0.02 [+0.00, +0.03] |
| B | 20 | afftdn | 51 | -0.057 [-0.063, -0.052] | +2.5 [+0.4, +5.4] | +0.02 [+0.01, +0.04] |
| B | 20 | dfn_mild | 51 | -0.002 [-0.006, +0.002] | +0.1 [-2.5, +2.4] | +0.19 [+0.14, +0.24] |
| B | 20 | dfn_full | 51 | -0.034 [-0.051, -0.021] | +0.1 [-2.8, +2.6] | +0.38 [+0.32, +0.45] |
| B | 20 | afftdn_floor | 51 | -0.076 [-0.083, -0.069] | +0.9 [-0.4, +2.6] | +0.03 [-0.00, +0.07] |
| B | 20 | dfn_prod | 51 | -0.002 [-0.005, +0.002] | +0.5 [-1.8, +2.7] | +0.18 [+0.14, +0.23] |
| B | 10 | afftdn_mild | 51 | -0.014 [-0.018, -0.010] | -0.7 [-2.2, +0.4] | +0.03 [+0.02, +0.04] |
| B | 10 | afftdn | 51 | -0.035 [-0.042, -0.028] | +0.1 [-1.6, +1.8] | +0.03 [+0.01, +0.04] |
| B | 10 | dfn_mild | 51 | +0.000 [-0.007, +0.007] | -3.1 [-7.8, +1.0] | +0.42 [+0.34, +0.51] |
| B | 10 | dfn_full | 51 | -0.061 [-0.084, -0.043] | +2.7 [-1.6, +7.2] | +0.72 [+0.62, +0.83] |
| B | 10 | afftdn_floor | 51 | -0.065 [-0.074, -0.055] | +0.3 [-2.5, +3.1] | +0.17 [+0.11, +0.23] |
| B | 10 | dfn_prod | 51 | -0.002 [-0.008, +0.004] | -1.4 [-5.8, +2.4] | +0.44 [+0.35, +0.53] |

## Measures

### Set healthy (A), after the production pipeline

Mean over speakers.

| SNR dB | variant | sim other | sim same | WER % | SIG | BAK | OVRL |
|---|---|---|---|---|---|---|---|
| clean | none | 0.810 | 1.000 | 15.8 | 3.53 | 3.98 | 3.22 |
| clean | afftdn_mild | 0.806 | 0.992 | 16.3 | 3.53 | 4.03 | 3.24 |
| clean | afftdn | 0.798 | 0.981 | 16.6 | 3.52 | 4.03 | 3.24 |
| clean | dfn_mild | 0.809 | 0.993 | 16.4 | 3.48 | 3.95 | 3.17 |
| clean | dfn_full | 0.807 | 0.991 | 16.7 | 3.48 | 3.99 | 3.19 |
| clean | afftdn_floor | 0.802 | 0.984 | 16.6 | 3.53 | 4.04 | 3.25 |
| clean | dfn_prod | 0.809 | 0.993 | 16.5 | 3.46 | 3.94 | 3.15 |
| 20 | none | 0.791 | 0.974 | 17.4 | 3.53 | 3.30 | 2.88 |
| 20 | afftdn_mild | 0.781 | 0.961 | 16.5 | 3.50 | 3.41 | 2.90 |
| 20 | afftdn | 0.773 | 0.945 | 17.5 | 3.48 | 3.43 | 2.90 |
| 20 | dfn_mild | 0.797 | 0.977 | 17.2 | 3.51 | 3.84 | 3.14 |
| 20 | dfn_full | 0.794 | 0.971 | 17.3 | 3.54 | 4.10 | 3.29 |
| 20 | afftdn_floor | 0.752 | 0.920 | 17.3 | 3.42 | 3.51 | 2.89 |
| 20 | dfn_prod | 0.797 | 0.977 | 17.1 | 3.52 | 3.85 | 3.15 |
| 10 | none | 0.762 | 0.935 | 19.7 | 3.30 | 2.49 | 2.36 |
| 10 | afftdn_mild | 0.755 | 0.925 | 19.9 | 3.33 | 2.57 | 2.41 |
| 10 | afftdn | 0.752 | 0.917 | 20.4 | 3.34 | 2.58 | 2.42 |
| 10 | dfn_mild | 0.767 | 0.937 | 18.8 | 3.50 | 3.40 | 2.91 |
| 10 | dfn_full | 0.752 | 0.912 | 22.7 | 3.48 | 4.10 | 3.23 |
| 10 | afftdn_floor | 0.711 | 0.865 | 21.3 | 3.35 | 2.94 | 2.58 |
| 10 | dfn_prod | 0.768 | 0.937 | 21.1 | 3.51 | 3.42 | 2.92 |
| 5 | none | 0.734 | 0.894 | 23.6 | 2.73 | 1.94 | 1.89 |
| 5 | afftdn_mild | 0.730 | 0.888 | 24.6 | 2.76 | 2.00 | 1.93 |
| 5 | afftdn | 0.728 | 0.884 | 24.1 | 2.77 | 2.01 | 1.94 |
| 5 | dfn_mild | 0.740 | 0.898 | 22.9 | 3.46 | 3.06 | 2.71 |
| 5 | dfn_full | 0.710 | 0.849 | 31.4 | 3.39 | 4.04 | 3.13 |
| 5 | afftdn_floor | 0.680 | 0.821 | 25.0 | 2.98 | 2.40 | 2.19 |
| 5 | dfn_prod | 0.741 | 0.897 | 25.1 | 3.47 | 3.07 | 2.72 |

### Set disordered (B), after the production pipeline

Mean over speakers.

| SNR dB | variant | sim same | CER % | SIG | BAK | OVRL |
|---|---|---|---|---|---|---|
| clean | none | 1.000 | 2.1 | 3.27 | 3.69 | 2.87 |
| clean | afftdn_mild | 0.972 | 2.2 | 3.25 | 3.72 | 2.86 |
| clean | afftdn | 0.925 | 4.1 | 3.25 | 3.74 | 2.87 |
| clean | dfn_mild | 0.992 | 2.0 | 3.25 | 3.76 | 2.87 |
| clean | dfn_full | 0.978 | 2.7 | 3.20 | 3.89 | 2.89 |
| clean | afftdn_floor | 0.916 | 2.9 | 3.21 | 3.78 | 2.85 |
| clean | dfn_prod | 0.992 | 2.6 | 3.24 | 3.76 | 2.87 |
| 20 | none | 0.945 | 3.2 | 3.30 | 3.00 | 2.57 |
| 20 | afftdn_mild | 0.924 | 5.3 | 3.27 | 3.10 | 2.59 |
| 20 | afftdn | 0.888 | 5.7 | 3.26 | 3.13 | 2.60 |
| 20 | dfn_mild | 0.943 | 3.3 | 3.25 | 3.55 | 2.76 |
| 20 | dfn_full | 0.911 | 3.2 | 3.24 | 3.95 | 2.95 |
| 20 | afftdn_floor | 0.869 | 4.1 | 3.19 | 3.29 | 2.60 |
| 20 | dfn_prod | 0.944 | 3.7 | 3.24 | 3.53 | 2.75 |
| 10 | none | 0.850 | 10.5 | 3.05 | 2.37 | 2.19 |
| 10 | afftdn_mild | 0.836 | 9.8 | 3.06 | 2.42 | 2.22 |
| 10 | afftdn | 0.815 | 10.6 | 3.05 | 2.42 | 2.21 |
| 10 | dfn_mild | 0.850 | 7.3 | 3.24 | 3.19 | 2.61 |
| 10 | dfn_full | 0.789 | 13.2 | 3.20 | 3.95 | 2.91 |
| 10 | afftdn_floor | 0.785 | 10.8 | 3.10 | 2.72 | 2.36 |
| 10 | dfn_prod | 0.848 | 9.1 | 3.25 | 3.21 | 2.63 |

### Set healthy (A), filter only, untrimmed

Mean over speakers.

| SNR dB | variant | sim other | sim same | LSD <4k dB | LSD >4k dB | SI-SDR dB |
|---|---|---|---|---|---|---|
| clean | afftdn_mild | 0.803 | 0.992 | 0.48 | 0.48 | 45.1 |
| clean | afftdn | 0.796 | 0.982 | 0.58 | 0.60 | 43.1 |
| clean | dfn_mild | 0.808 | 0.995 | 0.26 | 0.14 | 34.1 |
| clean | dfn_full | 0.806 | 0.994 | 0.36 | 0.19 | 31.7 |
| clean | afftdn_floor | 0.800 | 0.985 | 0.46 | 0.47 | 46.7 |
| clean | dfn_prod | 0.809 | 1.000 | 0.00 | 0.00 | 147.8 |
| 20 | none | 0.789 | 0.971 | 3.14 | 0.66 | 18.4 |
| 20 | afftdn_mild | 0.778 | 0.958 | 3.24 | 1.25 | 18.5 |
| 20 | afftdn | 0.769 | 0.941 | 3.46 | 1.64 | 18.4 |
| 20 | dfn_mild | 0.794 | 0.974 | 2.35 | 0.63 | 21.2 |
| 20 | dfn_full | 0.790 | 0.969 | 2.41 | 0.70 | 20.7 |
| 20 | afftdn_floor | 0.749 | 0.917 | 4.30 | 2.48 | 18.2 |
| 20 | dfn_prod | 0.789 | 0.971 | 3.14 | 0.66 | 18.4 |
| 10 | none | 0.759 | 0.932 | 6.14 | 2.18 | 8.4 |
| 10 | afftdn_mild | 0.752 | 0.923 | 5.88 | 1.92 | 8.5 |
| 10 | afftdn | 0.748 | 0.914 | 5.92 | 2.09 | 8.5 |
| 10 | dfn_mild | 0.764 | 0.935 | 4.04 | 1.44 | 14.8 |
| 10 | dfn_full | 0.748 | 0.911 | 3.86 | 1.50 | 15.6 |
| 10 | afftdn_floor | 0.707 | 0.862 | 6.70 | 3.32 | 8.5 |
| 10 | dfn_prod | 0.759 | 0.932 | 6.14 | 2.18 | 8.4 |
| 5 | none | 0.729 | 0.892 | 8.02 | 3.49 | 3.4 |
| 5 | afftdn_mild | 0.726 | 0.885 | 7.72 | 2.81 | 3.4 |
| 5 | afftdn | 0.724 | 0.881 | 7.72 | 2.79 | 3.4 |
| 5 | dfn_mild | 0.736 | 0.895 | 5.33 | 2.15 | 11.0 |
| 5 | dfn_full | 0.706 | 0.850 | 4.80 | 2.11 | 12.7 |
| 5 | afftdn_floor | 0.676 | 0.819 | 7.92 | 3.73 | 3.5 |
| 5 | dfn_prod | 0.729 | 0.892 | 8.02 | 3.49 | 3.4 |

### Set disordered (B), filter only, untrimmed

Mean over speakers.

| SNR dB | variant | sim same | LSD <4k dB | LSD >4k dB | SI-SDR dB |
|---|---|---|---|---|---|
| clean | afftdn_mild | 0.972 | 1.63 | 1.25 | 36.7 |
| clean | afftdn | 0.925 | 2.30 | 1.77 | 34.0 |
| clean | dfn_mild | 0.992 | 0.70 | 0.43 | 28.2 |
| clean | dfn_full | 0.978 | 1.12 | 0.54 | 25.8 |
| clean | afftdn_floor | 0.916 | 3.36 | 2.09 | 30.6 |
| clean | dfn_prod | 1.000 | 0.00 | 0.00 | 141.0 |
| 20 | none | 0.945 | 3.03 | 0.67 | 19.3 |
| 20 | afftdn_mild | 0.924 | 3.18 | 1.39 | 19.3 |
| 20 | afftdn | 0.888 | 3.62 | 1.93 | 19.3 |
| 20 | dfn_mild | 0.944 | 2.60 | 0.81 | 20.1 |
| 20 | dfn_full | 0.911 | 3.43 | 0.99 | 18.7 |
| 20 | afftdn_floor | 0.869 | 5.00 | 2.47 | 18.9 |
| 20 | dfn_prod | 0.945 | 3.03 | 0.67 | 19.3 |
| 10 | none | 0.851 | 6.41 | 2.11 | 9.3 |
| 10 | afftdn_mild | 0.837 | 5.85 | 1.92 | 9.4 |
| 10 | afftdn | 0.815 | 5.91 | 2.23 | 9.4 |
| 10 | dfn_mild | 0.851 | 4.17 | 1.41 | 15.0 |
| 10 | dfn_full | 0.789 | 5.25 | 1.56 | 14.8 |
| 10 | afftdn_floor | 0.785 | 6.52 | 2.71 | 9.5 |
| 10 | dfn_prod | 0.851 | 6.41 | 2.11 | 9.3 |

## Speech detection against the clean signal

recall and false alarm compare 10 ms frames; "speech cut off" is what the trimming really removes.

| set | SNR dB | variant | recall | false alarm | speech cut off (mean) | speech cut off (max) | rejected (<3 s) | no speech at all |
|---|---|---|---|---|---|---|---|---|
| A | clean | none | 1.000 | 0.000 | 0.0% | 0% | 0/22 | 0 |
| A | clean | afftdn_mild | 0.997 | 0.028 | 0.0% | 1% | 0/22 | 0 |
| A | clean | afftdn | 0.997 | 0.035 | 0.0% | 1% | 0/22 | 0 |
| A | clean | dfn_mild | 0.992 | 0.054 | 0.1% | 1% | 0/22 | 0 |
| A | clean | dfn_full | 0.989 | 0.084 | 0.1% | 1% | 0/22 | 0 |
| A | clean | afftdn_floor | 0.999 | 0.033 | 0.0% | 1% | 0/22 | 0 |
| A | clean | dfn_prod | 1.000 | 0.000 | 0.0% | 0% | 0/22 | 0 |
| A | 20 | none | 0.791 | 0.004 | 0.1% | 1% | 0/66 | 0 |
| A | 20 | afftdn_mild | 0.798 | 0.004 | 0.1% | 1% | 0/66 | 0 |
| A | 20 | afftdn | 0.799 | 0.005 | 0.1% | 1% | 0/66 | 0 |
| A | 20 | dfn_mild | 0.926 | 0.015 | 0.1% | 1% | 0/66 | 0 |
| A | 20 | dfn_full | 0.973 | 0.090 | 0.1% | 1% | 0/66 | 0 |
| A | 20 | afftdn_floor | 0.810 | 0.007 | 0.1% | 1% | 0/66 | 0 |
| A | 20 | dfn_prod | 0.791 | 0.004 | 0.1% | 1% | 0/66 | 0 |
| A | 10 | none | 0.638 | 0.018 | 1.2% | 8% | 0/66 | 0 |
| A | 10 | afftdn_mild | 0.640 | 0.019 | 1.1% | 8% | 0/66 | 0 |
| A | 10 | afftdn | 0.640 | 0.019 | 1.1% | 8% | 0/66 | 0 |
| A | 10 | dfn_mild | 0.792 | 0.010 | 0.2% | 1% | 0/66 | 0 |
| A | 10 | dfn_full | 0.955 | 0.081 | 0.1% | 1% | 0/66 | 0 |
| A | 10 | afftdn_floor | 0.652 | 0.026 | 0.9% | 8% | 0/66 | 0 |
| A | 10 | dfn_prod | 0.638 | 0.018 | 1.2% | 8% | 0/66 | 0 |
| A | 5 | none | 0.579 | 0.057 | 2.6% | 15% | 0/66 | 0 |
| A | 5 | afftdn_mild | 0.580 | 0.057 | 2.6% | 15% | 0/66 | 0 |
| A | 5 | afftdn | 0.581 | 0.057 | 2.6% | 15% | 0/66 | 0 |
| A | 5 | dfn_mild | 0.685 | 0.010 | 0.7% | 4% | 0/66 | 0 |
| A | 5 | dfn_full | 0.937 | 0.079 | 0.1% | 2% | 0/66 | 0 |
| A | 5 | afftdn_floor | 0.597 | 0.073 | 2.3% | 15% | 0/66 | 0 |
| A | 5 | dfn_prod | 0.579 | 0.057 | 2.6% | 15% | 0/66 | 0 |
| B | clean | none | 1.000 | 0.000 | 0.0% | 0% | - | 0 |
| B | clean | afftdn_mild | 0.999 | 0.017 | 0.0% | 0% | - | 0 |
| B | clean | afftdn | 0.999 | 0.019 | 0.0% | 0% | - | 0 |
| B | clean | dfn_mild | 0.992 | 0.106 | 0.0% | 0% | - | 0 |
| B | clean | dfn_full | 0.986 | 0.147 | 0.0% | 0% | - | 0 |
| B | clean | afftdn_floor | 0.998 | 0.047 | 0.0% | 0% | - | 0 |
| B | clean | dfn_prod | 1.000 | 0.000 | 0.0% | 0% | - | 0 |
| B | 20 | none | 0.885 | 0.001 | 0.2% | 5% | - | 0 |
| B | 20 | afftdn_mild | 0.889 | 0.002 | 0.1% | 5% | - | 0 |
| B | 20 | afftdn | 0.892 | 0.002 | 0.1% | 5% | - | 0 |
| B | 20 | dfn_mild | 0.970 | 0.078 | 0.1% | 5% | - | 0 |
| B | 20 | dfn_full | 0.977 | 0.193 | 0.1% | 5% | - | 0 |
| B | 20 | afftdn_floor | 0.911 | 0.009 | 0.1% | 5% | - | 0 |
| B | 20 | dfn_prod | 0.885 | 0.001 | 0.2% | 5% | - | 0 |
| B | 10 | none | 0.736 | 0.004 | 1.9% | 23% | - | 0 |
| B | 10 | afftdn_mild | 0.739 | 0.004 | 1.9% | 23% | - | 0 |
| B | 10 | afftdn | 0.739 | 0.004 | 1.9% | 23% | - | 0 |
| B | 10 | dfn_mild | 0.880 | 0.022 | 0.2% | 5% | - | 0 |
| B | 10 | dfn_full | 0.970 | 0.234 | 0.1% | 5% | - | 0 |
| B | 10 | afftdn_floor | 0.764 | 0.009 | 1.5% | 22% | - | 0 |
| B | 10 | dfn_prod | 0.736 | 0.004 | 1.9% | 23% | - | 0 |

## Speech detection on clean disordered voices

54 recordings. Kept part of the span first word to last word (Whisper): median 100%, minimum 63%. Voiced audio lost (energy reference, frames at most 35 dB below the 99th percentile): median 0.0%, maximum 43%. Outliers (span kept < 90 % or lost > 10 %): 2.

| recording | speaker | pathology | s | kept s | span kept | lost | lost with 1 s of -70 dBFS noise at both ends | p10 dBFS | p99 dBFS | threshold dBFS (term) | quiet frames |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 921 | 1513 | Dysarthrophonie | 2.7 | 1.6 | 63% | 43% | 0% | -30 | -21 | -26 (noise+9 or +35%) | 0% |
| 2329 | 2463 | Dysarthrophonie | 5.7 | 4.7 | 81% | 0% | 0% | -66 | -18 | -57 (noise+9 or +35%) | 40% |

## snr_db of the unfiltered pipeline

| set | added SNR dB | clips | no snr_db | min | p10 | median | p90 | max | AUC vs clean |
|---|---|---|---|---|---|---|---|---|---|
| A | clean | 22 | 0 | 25 | 28 | 38 | 42 | 44 | - |
| A | 20 | 66 | 0 | 15 | 17 | 18 | 20 | 22 | 1.00 |
| A | 10 | 66 | 0 | 10 | 10 | 11 | 12 | 15 | 1.00 |
| A | 5 | 66 | 0 | 6 | 7 | 8 | 8 | 13 | 1.00 |
| B | clean | 54 | 0 | 5 | 13 | 19 | 31 | 35 | - |
| B | 20 | 54 | 0 | 5 | 12 | 15 | 18 | 20 | 0.77 |
| B | 10 | 54 | 0 | 4 | 9 | 10 | 11 | 12 | 0.96 |

## Alignment of the filter outputs

| variant | largest |delay| in samples (24 kHz) | clips with |delay| > 1 |
|---|---|---|
| none | 0 | 0 |
| afftdn_mild | 0 | 0 |
| afftdn | 0 | 0 |
| dfn_mild | 0 | 0 |
| dfn_full | 0 | 0 |
| afftdn_floor | 0 | 0 |
| dfn_prod | 0 | 0 |

## Processing time

Seconds for 30 s of audio, 2 threads allowed, median of 5 runs on Darwin arm64 (developer Mac, not the server).

| step | seconds |
|---|---|
| filter afftdn_mild | 0.04 |
| filter afftdn | 0.04 |
| filter dfn_mild | 1.43 |
| filter dfn_full | 1.44 |
| filter afftdn_floor | 0.03 |
| decode (production, for comparison) | 0.02 |
| trim and gain (production, for comparison) | 0.01 |
