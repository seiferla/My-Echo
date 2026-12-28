"""The decision rule from README.md, fixed before the first results. Works on plain rows (dicts).

A row is one clip, condition, variant and stage:
set, speaker, item, condition, level ("clean", 20, 10, 5), variant, stage, snr_db and the measures.
"""
import numpy as np

SEED = 1234
STAGE = "pipeline"  # the primary stage: what Mistral would get
# dfn_prod was added after the decision; the rule itself is unchanged.
FILTERS = ["afftdn_mild", "afftdn", "dfn_mild", "dfn_full", "afftdn_floor", "dfn_prod"]


def speaker_means(rows: list[dict], set_: str, level, variant: str, measure: str, stage: str = STAGE) -> dict:
    """One value per speaker: the mean over that speaker's clips and noise types."""
    values: dict[str, list] = {}
    for row in rows:
        if (row["set"], row["level"], row["variant"], row["stage"]) == (set_, level, variant, stage) \
                and row.get(measure) is not None:
            values.setdefault(row["speaker"], []).append(row[measure])
    return {speaker: float(np.mean(v)) for speaker, v in values.items()}


def bootstrap(values: list[float], samples: int = 10_000) -> tuple[float, float]:
    """95 % interval of the mean, resampling speakers."""
    values = np.asarray(values, dtype=float)
    picks = np.random.default_rng(SEED).integers(0, len(values), (samples, len(values)))
    low, high = np.percentile(values[picks].mean(axis=1), [2.5, 97.5])
    return float(low), float(high)


def paired(rows: list[dict], set_: str, level, variant: str, measure: str, stage: str = STAGE) -> dict | None:
    """variant minus none, per speaker. Speakers without a value in one of the two are left out."""
    new = speaker_means(rows, set_, level, variant, measure, stage)
    base = speaker_means(rows, set_, level, "none", measure, stage)
    common = sorted(new.keys() & base.keys())
    if not common:
        return None
    differences = [new[s] - base[s] for s in common]
    low, high = bootstrap(differences)
    return {"n": len(common), "mean": float(np.mean(differences)), "median": float(np.median(differences)),
            "low": low, "high": high}


# (set, level, similarity measure) for the noisy rule. Set B has no second clip per speaker.
NOISY = [("A", 10, "sim_other"), ("A", 5, "sim_other"), ("B", 10, "sim_same")]
LEVELS = {"A": ["clean", 20, 10, 5], "B": ["clean", 20, 10]}


def word_checks(rows: list[dict], variant: str, stage: str) -> list[tuple[str, bool]]:
    """The checks of rule 3: the word or character error rate on every level."""
    checks = []
    for set_, levels in LEVELS.items():
        for level in levels:
            d = paired(rows, set_, level, variant, "error", stage)
            name = "WER" if set_ == "A" else "CER"
            checks.append((f"{set_} {level}: {name} {d['mean']:+.1f} points (<= +2.0)", d["mean"] <= 2.0))
    return checks


def decide(rows: list[dict], variant: str, stage: str = STAGE) -> dict:
    """Returns for rule 1-3: passed (bool) and the checks with their numbers."""
    checks = {1: [], 2: [], 3: []}
    for set_ in ("A", "B"):
        same = list(speaker_means(rows, set_, "clean", variant, "sim_same", stage).values())
        median = float(np.median(same)) if same else float("nan")
        checks[1].append((f"{set_} clean: median similarity to same clip {median:.3f} (>= 0.95)", median >= 0.95))
    other = paired(rows, "A", "clean", variant, "sim_other", stage)
    checks[1].append((f"A clean: similarity to other clip {other['mean']:+.3f} (>= -0.010)", other["mean"] >= -0.01))
    for set_, level, measure in NOISY:
        d = paired(rows, set_, level, variant, measure, stage)
        checks[2].append((f"{set_} {level} dB: {measure} {d['mean']:+.3f} [{d['low']:+.3f}, {d['high']:+.3f}] "
                          "(>= +0.020, interval above 0)", d["mean"] >= 0.02 and d["low"] > 0))
    if stage == "pipeline":  # words are only recognised after the pipeline
        checks[3] = word_checks(rows, variant, stage)
    return {rule: (all(ok for _, ok in items) if items else None, items) for rule, items in checks.items()}


def gate(rows: list[dict], variant: str, threshold: float) -> list[dict]:
    """"Filter only if snr_db < threshold": where the unfiltered pipeline measures no SNR or a higher
    one, the row of `none` counts for the variant."""
    by_key = {(r["item"], r["condition"], r["variant"], r["stage"]): r for r in rows}
    result = [r for r in rows if r["variant"] == "none"]
    for row in result[:]:
        key = (row["item"], row["condition"], variant, row["stage"])
        use_filter = row["snr_db"] is not None and row["snr_db"] < threshold
        chosen = by_key.get(key) if use_filter else row
        if chosen is not None:
            result.append({**chosen, "variant": variant})
    return result


def split_speakers(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Half of the speakers of each set to choose the threshold, the other half to check it."""
    first = set()
    for set_ in ("A", "B"):
        speakers = sorted({r["speaker"] for r in rows if r["set"] == set_})
        order = np.random.default_rng(SEED).permutation(len(speakers))
        first |= {(set_, speakers[i]) for i in order[:len(speakers) // 2]}
    return ([r for r in rows if (r["set"], r["speaker"]) in first],
            [r for r in rows if (r["set"], r["speaker"]) not in first])


def choose_threshold(rows: list[dict], variant: str) -> float | None:
    """The threshold that keeps rule 1 and gains most similarity on noisy clips. None: no threshold
    keeps rule 1."""
    best = None
    for threshold in range(10, 62, 2):
        gated = gate(rows, variant, threshold)
        if not decide(gated, variant)[1][0]:
            continue
        gain = float(np.mean([paired(gated, s, level, variant, m)["mean"] for s, level, m in NOISY]))
        if best is None or gain > best[0] + 1e-9:
            best = (gain, float(threshold))
    return best[1] if best else None
