"""Regression tests for matching decisions. No private recordings or accounts."""

import io
import json
import unittest
from threading import Lock
from unittest.mock import Mock, patch

import numpy as np
import soundfile as sf
from PIL import Image, PngImagePlugin

from src.database.config import Settings
from src.pipelines import voice_pipeline as voice
from src.pipelines.attendance import classroom
from src.pipelines.face_pipeline import _clear, _single_box
from src.pipelines.logic import (
    match_photo,
    match_photos,
    review_rows,
    sample_vectors as v,
    verify_linked_face,
)


def wav(x, rate=16000):
    data = io.BytesIO()
    sf.write(data, x, rate, format="WAV", subtype="FLOAT")
    return data.getvalue()


def dummy_png(tag):
    data = io.BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Comment", tag)
    Image.new("RGB", (100, 100), "#abcdef").save(data, "PNG", pnginfo=meta)
    return data.getvalue()


class Faces(unittest.TestCase):
    def setUp(self):
        self.roster = {
            1: {"name": "A", "face_embedding": v(0)},
            2: {"name": "B", "face_embedding": v(0.6)},
            3: {"name": "C", "face_embedding": None},
        }
        self.options = dict(radius=0.46, gap=0.055)

    def test_back_row_tiles_do_not_repeat_faces(self):
        import dlib
        from src.pipelines.face_pipeline import _group_boxes

        image = np.zeros((400, 1600, 3), dtype=np.uint8)
        first = dlib.rectangle(90, 80, 174, 164)
        edge = dlib.rectangle(870, 70, 930, 130)
        across = dlib.rectangle(70, 70, 130, 130)
        detector = Mock(side_effect=[[first], [first, edge], [across]])
        boxes = _group_boxes(image, detector)
        self.assertEqual(len(boxes), 2)
        self.assertEqual((boxes[1].center().x, boxes[1].center().y), (900, 100))

    def test_whole_class_and_multiple_views(self):
        records = [
            dict(id=str(i), name=str(i), email=str(i), face=json.dumps(v(i * 0.65)))
            for i in range(4)
        ]
        stats = {}
        with (
            patch(
                "src.pipelines.attendance.decode",
                side_effect=[
                    np.zeros((2, 2), dtype=np.uint8),
                    np.ones((2, 2), dtype=np.uint8),
                ],
            ),
            patch(
                "src.pipelines.attendance.get_face_embeddings",
                side_effect=[[v(0.01), v(0.63), v(1.28), v(1.94)], [v(0.02), None]],
            ),
        ):
            rows, unknown, _ = classroom(
                records,
                [b"one", b"two"],
                None,
                Settings(demo=False, biometrics=True),
                stats=stats,
            )
        self.assertEqual([r["Status"] for r in rows], ["Present"] * 4)
        self.assertEqual((stats["detected"], stats["matched"], unknown), (6, 4, 1))

    def test_strict_login(self):
        profile = {"student_id": 1, "face_embedding": v(0)}
        for faces in (
            [v(0), v(0)],
            [],
            None,
            [None],
            [[0.0] * 128],
            [v(np.inf)],
            [v(0.6)],
        ):
            self.assertFalse(verify_linked_face(1, profile, faces, max_distance=0.42))
        self.assertFalse(verify_linked_face(2, profile, [v(0)], max_distance=0.42))
        for bad in (-1, 0, np.inf, np.nan, 5):
            self.assertFalse(verify_linked_face(1, profile, [v(0)], max_distance=bad))
        self.assertTrue(verify_linked_face(1, profile, [v(0.05)], max_distance=0.42))

    def test_second_scan_finds_extra_or_different_face(self):
        import dlib

        image = np.zeros((200, 300, 3), dtype=np.uint8)
        box = dlib.rectangle(20, 20, 140, 140)
        second = dlib.rectangle(180, 50, 240, 110)
        for refined in ([], [second], [box, second]):
            detector = Mock(side_effect=[[box], refined])
            with self.assertRaises(ValueError):
                _single_box(image, detector)
            self.assertEqual(detector.call_count, 2)

    def test_face_quality_ignores_busy_background(self):
        chip = np.random.default_rng(1).integers(0, 255, (150, 150, 3), dtype=np.uint8)
        self.assertTrue(_clear(chip))
        chip[25:-25, 25:-25] = 100
        self.assertFalse(_clear(chip))
        chip[25:-25, 25:-25] = np.arange(100, dtype=np.uint8)[:, None, None]
        self.assertFalse(_clear(chip))

    def test_repeated_faces_within_photo_need_review(self):
        hits, flags, missed = match_photo(
            [None, v(0.01), v(0.02), v(0.58), v(2)], self.roster, **self.options
        )
        self.assertEqual((hits, flags, missed), ({2}, {1}, 4))

    def test_near_duplicate_crops_vote_for_different_people(self):
        # Both are clear winners in isolation, but the captures are too similar.
        for photos in ({"A": [v(0.25)], "B": [v(0.35)]}, {"A": [v(0.35), v(0.25)]}):
            results = match_photos(photos, self.roster, **self.options)
            self.assertEqual(sum(r[2] for r in results.values()), 2)
            rows = review_rows(self.roster, results, [1, 2])
            self.assertTrue(all(r["Status"] == "Review" for r in rows))

    def test_no_tiebreak_by_id_or_order(self):
        for ids in ((1, "x"), ("x", 1)):
            gallery = {i: {"face_embedding": v(0.12)} for i in ids}
            hits, flags, n = match_photo([v(0.12)], gallery, **self.options)
            self.assertEqual((hits, flags, n), (set(), set(ids), 1))

    def test_metadata_only_photo_copy_and_ambiguous_overlap(self):
        records = [
            dict(
                id=i, email=str(i), name=p["name"], face=json.dumps(p["face_embedding"])
            )
            for i, p in self.roster.items()
        ]
        images = [dummy_png("a"), dummy_png("b")]
        with patch(
            "src.pipelines.attendance.get_face_embeddings",
            return_value=[v(0.04), v(0.6), None],
        ) as detect:
            rows, missed, repeats = classroom(
                records, images, None, Settings(demo=False, biometrics=True)
            )
        self.assertEqual((detect.call_count, len(rows), missed, repeats), (1, 3, 1, 1))
        self.assertEqual([r["Status"] for r in rows], ["Present", "Present", "Review"])
        with self.assertRaises(ValueError):
            classroom(records + [records[0]], [], None, Settings())

    def test_multiple_photos_do_not_duplicate_marks(self):
        results = match_photos(
            {"a": [v(0.01)], "b": [v(0.02), v(0.6)]}, self.roster, **self.options
        )
        rows = review_rows(self.roster, results, [1, 1, 3])
        self.assertEqual([r["Status"] for r in rows], ["Present", "Present", "Review"])
        self.assertEqual(rows[0]["Evidence"], "Voice + a + b")


class Voices(unittest.TestCase):
    def setUp(self):
        self.a, self.b = np.eye(256)[:2]
        self.gallery = {1: self.a, 2: self.b}

    def test_wav_conversion(self):
        t = np.arange(48000) / 48000
        channel = 0.25 * np.sin(440 * 2 * np.pi * t) + 0.1
        x = voice.samples(wav(np.stack([channel, channel], axis=1), 48000))
        self.assertEqual(x.shape, (16000,))
        self.assertLess(abs(x.mean()), 0.001)

    def test_invalid_recordings(self):
        for audio in (
            b"invalid",
            wav(np.zeros(16000)),
            wav(np.full(16000, np.nan)),
            wav(np.ones((16000, 3))),
            wav(np.ones(4000)),
        ):
            with self.assertRaises(ValueError):
                voice.samples(audio)
        for x in (
            np.sin(np.arange(64000) * 0.05),
            np.random.default_rng(2).normal(0, 0.1, 64000),
        ):
            with patch.object(
                voice,
                "load_voice_encoder",
                side_effect=AssertionError("Unexpected inference"),
            ):
                self.assertIsNone(voice.encode(x.astype(np.float32)))

    def test_invalid_and_tied_scores(self):
        for invalid in (np.nan, np.inf, -1, 0, 2):
            with self.assertRaises(ValueError):
                voice.identify_speaker(self.a, self.gallery, invalid)
        for invalid in (np.zeros(256), np.ones(128), np.full(256, np.nan)):
            with self.assertRaises(ValueError):
                voice.identify_speaker(invalid, self.gallery, 0.78)
        self.assertIsNone(
            voice.identify_speaker(self.a, {1: self.a, "B": self.a}, 0.78)
        )

    def test_reject_short_or_inconsistent_enrollment(self):
        encoder = Mock()
        encoder.embed_utterance.return_value = (self.a, [self.a, self.b], [])
        with patch.object(voice, "load_voice_encoder", return_value=(encoder, Lock())):
            self.assertIsNone(voice._embedding(np.ones(16000)))
            self.assertIsNone(voice._embedding(np.ones(64000)))
        encoder.embed_utterance.assert_called_once()
        with patch.object(voice, "_turns", return_value=[np.ones(64000)] * 2):
            self.assertIsNone(voice.encode(np.ones(128000)))

    def test_require_agreement_across_windows(self):
        weak = (self.a + self.b) / 2**0.5
        for votes, expected in (
            ([self.a, self.b, self.a], set()),
            ([self.a, weak, weak], set()),
            ([self.a, self.a, weak], {1}),
            ([self.a, self.a], {1}),
        ):
            with (
                patch.object(voice, "samples"),
                patch.object(voice, "_turns", return_value=[1, 2]),
                patch.object(
                    voice, "_embedding", return_value=(self.a, np.stack(votes))
                ),
            ):
                self.assertEqual(
                    voice.process_bulk_audio(b"audio", self.gallery, 0.78), expected
                )

    def test_voice_never_marks_present_on_its_own(self):
        rows = review_rows({1: {"name": "A"}}, {}, [1, 1, 1])
        self.assertEqual(
            (len(rows), rows[0]["Status"], rows[0]["Evidence"]), (1, "Review", "Voice")
        )
