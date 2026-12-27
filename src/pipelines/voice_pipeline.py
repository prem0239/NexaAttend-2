"""Short speech segments provide suggestions only. Students may always opt out."""

from io import BytesIO
from threading import Lock
import numpy as np
import streamlit as st


@st.cache_resource(show_spinner=False)
def load_voice_encoder():
    import torch
    from resemblyzer import VoiceEncoder

    torch.set_num_threads(1)
    return VoiceEncoder(device="cpu", verbose=False), Lock()


def samples(data):
    import soundfile as sf

    if len(data) > 6_000_000:
        raise ValueError("Audio too large.")
    with sf.SoundFile(BytesIO(data)) as audio:
        if (
            audio.format != "WAV"
            or audio.channels > 2
            or not 8000 <= audio.samplerate <= 48000
            or not 1 <= audio.frames / audio.samplerate <= 90
        ):
            raise ValueError("Use a 1 to 90 second WAV recording.")
        x = audio.read(dtype="float32", always_2d=True).mean(axis=1)
        sr = audio.samplerate
    if not np.isfinite(x).all() or float(np.std(x)) < 0.002:
        raise ValueError("No clear speech.")
    if sr != 16000:
        import librosa

        x = librosa.resample(x, orig_sr=sr, target_sr=16000)
    return x


def encode(x):
    from resemblyzer import preprocess_wav

    wave = preprocess_wav(x)
    if len(wave) < 8000:
        return None
    encoder, lock = load_voice_encoder()
    with lock:
        vec = encoder.embed_utterance(wave)
    return vec.tolist() if np.isfinite(vec).all() else None


def get_voice_embedding(data):
    vec = encode(samples(data))
    if not vec:
        raise ValueError("Try a longer recording with clear speech.")
    return vec


def identify_speaker(query, candidates, threshold):
    def unit(x):
        x = np.asarray(x, dtype=float)
        if x.shape != (256,) or not np.isfinite(x).all() or np.linalg.norm(x) < 1e-9:
            raise ValueError("Invalid voice data")
        return x / np.linalg.norm(x)

    x = unit(query)
    scores = sorted(
        [(float(x @ unit(v)), k) for k, v in candidates.items()], reverse=True
    )
    if (
        not scores
        or scores[0][0] < threshold
        or (len(scores) > 1 and scores[0][0] - scores[1][0] < 0.06)
    ):
        return None
    return scores[0][1]


def process_bulk_audio(data, candidates, threshold):
    if not candidates:
        return set()
    import librosa

    x = samples(data)
    found = set()
    for a, b in librosa.effects.split(x, top_db=30):
        if b - a < 12000:
            continue
        vector = encode(x[a:b])
        if vector:
            who = identify_speaker(vector, candidates, threshold)
            if who is not None:
                found.add(who)
    return found
