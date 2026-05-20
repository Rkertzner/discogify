"""BPM estimation via librosa tempogram autocorrelation."""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


def estimate(audio: np.ndarray, sample_rate: int) -> Optional[float]:
    """
    Estimate BPM from a mono audio waveform using onset-strength autocorrelation.

    Uses librosa.feature.tempo, which is more robust than beat_track for
    steady electronic music — it finds the dominant period in the tempogram
    rather than trying to track individual beats.

    Returns:
        Estimated BPM as a float, or None if estimation fails.
    """
    try:
        import librosa

        onset_env = librosa.onset.onset_strength(y=audio, sr=sample_rate)
        tempo = librosa.feature.tempo(onset_envelope=onset_env, sr=sample_rate)
        bpm = float(np.atleast_1d(tempo)[0])
        return round(bpm, 2)

    except Exception as exc:
        logger.warning("BPM estimation failed: %s", exc)
        return None
