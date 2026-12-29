"""Offline model checks with synthetic signals. Run from the project root.

Requires FFmpeg with the flite filter, only for this test. No media files,
credentials, database or internet connection are used. These fixtures exercise
the actual inference path. They cannot establish accuracy on people.
"""

import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.database.config import Settings
from src.pipelines.attendance import classroom
from src.pipelines.face_pipeline import one_face
from src.pipelines.logic import verify_linked_face
from src.pipelines.voice_pipeline import (
    get_voice_embedding,
    process_bulk_audio,
    samples,
)


def pattern(seed=7):
    """Synthetic contrast pattern with a known dlib detection."""
    y, x = np.mgrid[-150:150, -150:150]

    def blob(a, b, c, d):
        return np.exp(-(((x - a) / c) ** 2) - ((y - b) / d) ** 2)

    q = (x / 88) ** 2 + ((y + 6) / 117) ** 2
    z = 188 - 50 * q + 17 * blob(0, -45, 68, 36) + 15 * blob(0, 29, 69, 73)
    z = np.where(q < 1, z, 72)
    z = np.where((q < 1.05) & (y < -88 + 0.006 * x * x), 37, z)
    z -= 40 * blob(0, -70, 70, 18)
    for side in [-1, 1]:
        a = side * 38
        z -= 64 * blob(a, -24, 27, 22)
        z -= 79 * blob(a, -37, 20, 4)
        z -= 35 * blob(a, -18, 21, 9)
        z += 130 * blob(a, -18, 18, 6)
        z -= 181 * blob(a, -18, 6, 7)
        z += 55 * blob(a - 2, -20, 1.7, 1.7)
        z -= 30 * blob(a * 0.45, 7, 7, 24)
        z -= 82 * blob(side * 11, 25, 5, 4)
        z += 27 * blob(a, 9, 24, 20)
        z -= 30 * blob(side * 29, 57, 6, 6)
    z += 55 * blob(0, 8, 9, 23)
    z -= 55 * blob(0, 28, 19, 4)
    z -= 45 * blob(0, 46, 28, 9) + 93 * blob(0, 52, 32, 3) + 33 * blob(0, 64, 23, 6)
    z += np.random.default_rng(seed).normal(0, 3, x.shape)
    return np.clip(z, 0, 255).astype(np.uint8)


def png(x, blur=0):
    output = io.BytesIO()
    image = Image.fromarray(x)
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    image.save(output, format="PNG")
    return output.getvalue()


def speech(speaker, text):
    return subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"flite=text={text}:voice={speaker}",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "wav",
            "pipe:1",
        ]
    )


def wav(x):
    output = io.BytesIO()
    sf.write(output, x, 16000, format="WAV")
    return output.getvalue()


def run():
    cfg = Settings(demo=False, biometrics=True)
    profile = one_face(png(pattern()))
    capture = png(pattern(17))
    double = png(np.hstack([pattern(), pattern()]))
    assert verify_linked_face(
        1,
        {"student_id": 1, "face_embedding": profile},
        [one_face(capture)],
        max_distance=cfg.verify_radius,
    )
    for photo in (double, png(pattern(), blur=5)):
        try:
            one_face(photo)
        except ValueError:
            continue
        raise AssertionError("Single-face check accepted an invalid capture")
    print("PASS · dlib enrollment, repeat capture, blur and multi-face rejection")

    from src.database import face_signin, student_pass
    from src.database.db import Store

    db = Store()
    db.register("T", "teacher@example.invalid", "Teacher", "teacher")
    sid = db.create_subject("T", "Demo", "CS", "A")
    private = student_pass.enroll(
        cfg, db, db.subjects("T")[0]["invite"], "Example", "1"
    )
    account, access, _ = student_pass.sign_in(cfg, db, private)
    db.membership("T", sid, account["id"], "approve")
    db.update_templates(account["id"], face=profile)
    token = face_signin.link(cfg, db, access)
    assert face_signin.sign_in(cfg, db, token, capture)[0]["id"] == account["id"]
    print("PASS · paired camera sign-in with a synthetic portrait")
    speakers = ["slt", "awb", "rms", "kal16"]
    enroll = "This is a practice recording for our attendance register in the computer science class."
    probe = "We are here to learn together this morning and I am ready for the lesson."
    voices = {k: get_voice_embedding(speech(k, enroll)) for k in speakers}
    clips = [samples(speech(k, probe)) for k in speakers]
    for speaker, clip in zip(speakers, clips, strict=True):
        assert process_bulk_audio(wav(clip), voices, cfg.voice_similarity) == {speaker}
        others = {k: v for k, v in voices.items() if k != speaker}
        assert not process_bulk_audio(wav(clip), others, cfg.voice_similarity)
    mixed = wav(np.concatenate((clips[0][:-6000], clips[2][5000:])))
    assert not process_bulk_audio(mixed, voices, cfg.voice_similarity)
    print(
        "PASS · four synthetic voices, different phrases, absent speakers and a mixed turn"
    )

    records = [
        dict(
            id=k,
            name=k,
            email=k,
            voice=json.dumps(voices[k]),
            face=json.dumps(profile) if i == 0 else None,
        )
        for i, k in enumerate(speakers)
    ]
    combined = wav(
        np.concatenate([np.r_[x, np.zeros(16000)] for x in clips + [clips[0]]])
    )
    stats = {}
    rows, unknown, repeats = classroom(
        records, [capture, capture], combined, cfg, stats=stats
    )
    assert stats == dict(photos=1, audio=True, detected=1, matched=1, voices=4)
    assert (len(rows), unknown, repeats) == (4, 0, 1)
    assert rows[0]["Evidence"] == "Photo 1 + Voice" and rows[0]["Status"] == "Present"
    assert all(r["Evidence"] == "Voice" and r["Status"] == "Review" for r in rows[1:])
    rows, unknown, _ = classroom(records, [double], None, cfg)
    assert unknown == 2 and all(r["Status"] == "Review" for r in rows)
    print(
        "PASS · repeated photo, repeated speech, conflicting detections and voice-only review"
    )


if __name__ == "__main__":
    run()
