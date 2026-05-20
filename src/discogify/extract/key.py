"""Key estimation via librosa chroma + Krumhansl-Schmuckler key profiles."""
from __future__ import annotations

import logging

import numpy as np

logger = logging.getLogger(__name__)

# Krumhansl-Schmuckler key profiles
_MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09,
                            2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53,
                            2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

_PITCH_CLASSES = ["C", "C#", "D", "D#", "E", "F",
                  "F#", "G", "G#", "A", "A#", "B"]

# Minimum correlation to report a key (below this → "?")
_MIN_CONFIDENCE = 0.85


def estimate(audio: np.ndarray, sample_rate: int) -> str:
    """
    Estimate the musical key from a mono waveform.

    Returns a string like "Am", "F#", "Bb". Returns "?" if confidence is too
    low (e.g. highly percussive tracks with sparse harmonic content).
    """
    try:
        import librosa

        chroma = librosa.feature.chroma_cqt(y=audio, sr=sample_rate)
        mean_chroma = chroma.mean(axis=1)  # shape (12,)

        best_key = "?"
        best_corr = -np.inf

        for root in range(12):
            rotated = np.roll(mean_chroma, -root)

            maj_corr = float(np.corrcoef(rotated, _MAJOR_PROFILE)[0, 1])
            min_corr = float(np.corrcoef(rotated, _MINOR_PROFILE)[0, 1])

            if maj_corr > best_corr:
                best_corr = maj_corr
                best_key = _PITCH_CLASSES[root]

            if min_corr > best_corr:
                best_corr = min_corr
                best_key = _PITCH_CLASSES[root] + "m"

        return best_key if best_corr >= _MIN_CONFIDENCE else "?"

    except Exception as exc:
        logger.warning("Key estimation failed: %s", exc)
        return "?"
