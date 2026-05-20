"""CLAP embedding extraction via LAION CLAP (laion/clap-htsat-unfused)."""
from __future__ import annotations

import logging

import numpy as np

from discogify import config

logger = logging.getLogger(__name__)

_model = None

_CHUNK_SEC = 10    # CLAP was trained on 10-second clips
_HOP_SEC = 5       # 50% overlap between chunks


def _get_model():
    global _model
    if _model is None:
        logger.info("Loading CLAP model %s (first run may take a while)…", config.CLAP_MODEL)
        import torch
        from transformers import ClapModel, ClapProcessor

        processor = ClapProcessor.from_pretrained(config.CLAP_MODEL)
        model = ClapModel.from_pretrained(config.CLAP_MODEL)
        model.eval()

        if torch.backends.mps.is_available():
            device = torch.device("mps")
            logger.info("Using MPS (Apple Metal) for CLAP inference")
        else:
            device = torch.device("cpu")
            logger.info("Using CPU for CLAP inference")

        model = model.to(device)
        _model = (processor, model, device)
        logger.info("CLAP model loaded.")
    return _model


def embed(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """
    Compute a 512-dimensional CLAP embedding for a mono audio array.

    Splits the track into 10-second chunks (50% overlap), computes a CLAP
    embedding per chunk, then average-pools across all chunks and L2-normalises.
    Processes one chunk at a time to keep memory usage low (~2 MB/chunk).

    Returns:
        float32 array of shape (512,), L2-normalised
    """
    import torch

    processor, model, device = _get_model()

    chunk_samples = _CHUNK_SEC * sample_rate
    hop_samples = _HOP_SEC * sample_rate

    # Build chunk start indices
    starts = list(range(0, max(1, len(audio) - chunk_samples + 1), hop_samples))
    if not starts:
        starts = [0]

    try:
        import psutil
        _proc = psutil.Process()
    except ImportError:
        _proc = None

    n_chunks = len(starts)
    logger.info("Processing %d chunks (%.0fs track, 10s chunks, 50%% overlap)", n_chunks, len(audio) / sample_rate)

    embeddings = []
    for i, start in enumerate(starts):
        chunk = audio[start : start + chunk_samples]
        # Pad last chunk if shorter than chunk_samples
        if len(chunk) < chunk_samples:
            chunk = np.pad(chunk, (0, chunk_samples - len(chunk)))

        # Resample chunk to 48kHz if needed (audio may be loaded at 22050)
        if sample_rate != 48000:
            import librosa as _librosa
            chunk = _librosa.resample(chunk, orig_sr=sample_rate, target_sr=48000)

        inputs = processor(audio=chunk, sampling_rate=48000, return_tensors="pt")
        inputs = {k: v.to(device) for k, v in inputs.items()}

        with torch.no_grad():
            vec = model.get_audio_features(**inputs)[0].cpu().numpy().astype(np.float32)
        embeddings.append(vec)

        if _proc is not None:
            mem_mb = _proc.memory_info().rss / 1024 / 1024
            cpu_pct = _proc.cpu_percent(interval=None)
            logger.info("  chunk %d/%d — RAM: %.0f MB  CPU: %.0f%%", i + 1, n_chunks, mem_mb, cpu_pct)
        else:
            logger.info("  chunk %d/%d", i + 1, n_chunks)

    # Average-pool across chunks
    pooled = np.mean(embeddings, axis=0)
    norm = np.linalg.norm(pooled)
    if norm > 0:
        pooled = pooled / norm
    return pooled
