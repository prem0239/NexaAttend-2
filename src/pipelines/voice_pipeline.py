"""Speech quality checks and conservative classroom suggestions, never login."""

from io import BytesIO
from threading import Lock

import numpy as np
import streamlit as st

_RATE = 16000
_FRAME = 480  # 30 ms for WebRTC VAD
_MARGIN = 0.06


@st.cache_resource(show_spinner=False)
def load_voice_encoder():
    import torch
    from resemblyzer import VoiceEncoder

    torch.set_num_threads(1)
    return VoiceEncoder(device="cpu", verbose=False), Lock()


def samples(data):
    import soundfile as sf

    if not data or len(data) > 6_000_000:
        raise ValueError("Audio too large or empty.")
    try:
        with sf.SoundFile(BytesIO(data)) as audio:
            sr = audio.samplerate
            if (
                audio.format != "WAV"
                or audio.channels not in (1, 2)
                or not 8000 <= sr <= 48000
                or not 1 <= audio.frames / sr <= 90
            ):
                raise ValueError("Use a 1 to 90 second WAV recording.")
            frames = audio.read(dtype="float32", always_2d=True)
            if len(frames) != audio.frames or not np.isfinite(frames).all():
                raise ValueError("Incomplete or invalid audio.")
            x = frames.mean(axis=1)
    except sf.LibsndfileError as exc:
        raise ValueError("Use an intact WAV recording.") from exc
    if np.max(np.abs(x)) > 1.01 or float(np.std(x)) < 0.002:
        raise ValueError("No clear speech.")
    # Remove DC before finding speech. Keep resampling out of the model lock.
    x -= x.mean()
    if sr != _RATE:
        from scipy.signal import resample_poly

        x = resample_poly(x, _RATE, sr)
    return np.clip(x, -1.0, 1.0)


def _turns(x):
    """Split at sustained pauses, not every brief pause within a sentence."""
    import webrtcvad

    frames = x[: len(x) // _FRAME * _FRAME].reshape(-1, _FRAME)
    if not len(frames):
        return
    vad = webrtcvad.Vad(2)
    pcm = np.rint(frames * 32767).astype("<i2")
    energy = np.sqrt(np.mean(frames**2, axis=1))
    speech = np.array([vad.is_speech(frame.tobytes(), _RATE) for frame in pcm])
    active = np.flatnonzero(speech & (energy >= 0.002))
    if not len(active):
        return
    for group in np.split(active, np.flatnonzero(np.diff(active) > 15) + 1):
        if len(group) < 60:  # at least 1.8 s of speech activity
            continue
        # Exclude steady hum / noise and badly saturated turns independently.
        low, high = np.percentile(energy[group], [10, 90])
        if high < 1.6 * low:
            continue
        wave = x[group[0] * _FRAME : (group[-1] + 1) * _FRAME]
        if np.mean(np.abs(wave) >= 0.995) > 0.01:
            continue
        yield wave


def _unit(vector):
    arr = np.asarray(vector, dtype=np.float64)
    if arr.shape != (256,) or not np.isfinite(arr).all():
        raise ValueError("Invalid voice data")
    norm = np.linalg.norm(arr)
    if not np.isfinite(norm) or norm < 1e-9:
        raise ValueError("Invalid voice data")
    return arr / norm


def _embedding(wave):
    # The model uses 1.6 s windows. A single padded window is insufficient.
    if len(wave) < int(2.1 * _RATE):
        return None
    # Restore quiet speech toward the encoder's -30 dBFS target without
    # amplifying background gaps or clipping high peaks.
    rms = float(np.sqrt(np.mean(wave**2)))
    if not np.isfinite(rms) or rms < 0.002:
        return None
    if rms < 10 ** (-30 / 20):
        gain = min(10 ** (-30 / 20) / rms, 1 / float(np.max(np.abs(wave))))
        wave = wave * gain
    encoder, lock = load_voice_encoder()
    with lock:
        vector, partials, _ = encoder.embed_utterance(wave, return_partials=True)
    if len(partials) < 2:
        return None
    try:
        mean = _unit(vector)
        parts = np.stack([_unit(v) for v in partials])
    except ValueError:
        return None
    # A change of speaker without a pause can fool the mean embedding.
    if np.min(parts @ parts.T) < 0.60:
        return None
    return mean, parts


def encode(x):
    """Reject enrollment with multiple speech turns or inconsistent windows."""
    turns = list(_turns(x))
    if len(turns) != 1:
        return None
    embedding = _embedding(turns[0])
    return embedding[0].tolist() if embedding is not None else None


def get_voice_embedding(data):
    vec = encode(samples(data))
    if not vec:
        raise ValueError("Record one speaker talking clearly for about five seconds.")
    return vec


def _gallery(candidates, threshold):
    if not 0 < threshold <= 1:
        raise ValueError("Use a finite voice threshold between zero and one.")
    ids = list(candidates)
    return ids, np.array([_unit(candidates[k]) for k in ids])


def _winner(scores, threshold):
    top = int(np.argmax(scores))
    if scores[top] < threshold:
        return None
    if len(scores) > 1 and scores[top] - np.partition(scores, -2)[-2] < _MARGIN:
        return None
    return top


def identify_speaker(query, candidates, threshold):
    ids, gallery = _gallery(candidates, threshold)
    if not ids:
        return None
    index = _winner(gallery @ _unit(query), threshold)
    return ids[index] if index is not None else None


def process_bulk_audio(data, candidates, threshold):
    ids, gallery = _gallery(candidates, threshold)
    if not ids:
        return set()
    found = set()
    for wave in _turns(samples(data)):
        embedding = _embedding(wave)
        if embedding is None:
            continue
        mean, parts = embedding
        top = _winner(gallery @ mean, threshold)
        if top is None:
            continue
        votes = [_winner(scores, threshold) for scores in parts @ gallery.T]
        # At least two windows and a majority must agree. A confident vote
        # for any different student vetoes the entire turn.
        if (
            votes.count(top) >= 2
            and votes.count(top) * 2 > len(votes)
            and all(vote is None or vote == top for vote in votes)
        ):
            found.add(ids[top])
    return found
