import unittest
import json
from unittest.mock import patch
from types import SimpleNamespace
import time
from datetime import date
from pathlib import Path
import os
import numpy as np
from streamlit.testing.v1 import AppTest
from src.database.auth import authenticate, demo_store, confirm_face, check_session
from src.database.config import Settings
from src.database.db import Conflict
from src.pipelines.logic import match_photo, sample_vectors as v, decisions
from src.pipelines.attendance import classroom
from src.pipelines.voice_pipeline import identify_speaker
from src.screens.reports import csv_safe


class Register(unittest.TestCase):
    def setUp(self):
        self.db = demo_store()
        self.teacher = "demo-teacher"
        self.sid = self.db.subjects(self.teacher)[0]["id"]
        self.roster = self.db.roster(self.teacher, self.sid)
        self.scope = (self.teacher, self.sid, date.today().isoformat(), 1)
        self.marks = {r["id"]: True for r in self.roster}

    def test_repeat_save(self):
        self.assertEqual(self.db.save(*self.scope, self.marks), "saved")
        self.assertEqual(self.db.save(*self.scope, self.marks), "already_saved")
        self.assertEqual(len(self.db.history("demo-1")), 9)
        with self.assertRaises(Conflict):
            self.db.save(*self.scope, {k: False for k in self.marks})
        self.db.save(*self.scope[:3], 2, self.marks)
        self.assertEqual(len(self.db.history("demo-1")), 10)

    def test_bad_save_rolls_back(self):
        with self.assertRaises(Conflict):
            self.db.save(*self.scope, {"demo-1": True})
        self.assertEqual(self.db.save(*self.scope, self.marks), "saved")

    def test_not_teacher(self):
        with self.assertRaises(PermissionError):
            self.db.save("demo-1", *self.scope[1:], self.marks)
        with self.assertRaises(PermissionError):
            self.db.roster("demo-1", self.sid, profiles=True)
        with self.assertRaises(PermissionError):
            self.db.records("demo-1", self.sid)

    def test_enroll(self):
        sid = self.db.create_subject(self.teacher, "Python", "PY", "A")
        invite = self.db.get("SELECT invite FROM subjects WHERE id=?", sid)["invite"]
        self.assertTrue(self.db.join("demo-1", invite))
        self.assertFalse(self.db.join("demo-1", invite))
        self.assertFalse(self.db.roster(self.teacher, sid))
        with self.assertRaises(PermissionError):
            self.db.membership("demo-1", sid, "demo-1", "approve")
        self.db.membership(self.teacher, sid, "demo-1", "approve")
        self.assertEqual(len(self.db.roster(self.teacher, sid)), 1)

    def test_one_account_only(self):
        for student, offset in (("demo-1", 0.1), ("demo-2", 0.7)):
            self.db.update_templates(student, face=v(offset), gate=True)
        self.assertTrue(confirm_face(self.db, "demo-1", [v(0.11)], 0.1))
        for faces in ([], [v(0.7)], [v(0.11), v(0.7)], [v(float("nan"))]):
            self.assertFalse(confirm_face(self.db, "demo-1", faces, 0.1))
        self.db.update_templates("demo-1", remove=True)
        self.assertFalse(confirm_face(self.db, "demo-1", [v(0.1)], 0.1))

    def test_supabase_identity(self):
        cfg = Settings(teachers=("prof@example.invalid",), demo=False)
        u = SimpleNamespace(
            id="usr1",
            email="student@example.invalid",
            email_confirmed_at="yes",
            user_metadata={"display_name": "Example", "role": "teacher"},
        )
        result = SimpleNamespace(
            user=u,
            session=SimpleNamespace(access_token="test", expires_at=time.time() + 5000),
        )
        with patch("src.database.auth.client") as client:
            client.return_value.auth.sign_in_with_password.return_value = result
            row, _, _ = authenticate(cfg, self.db, u.email, "example")
            self.assertEqual(row["role"], "student")
            u.email_confirmed_at = None
            with self.assertRaises(PermissionError):
                authenticate(cfg, self.db, u.email, "example")
        self.assertIsNone(check_session(cfg, self.db, {"until": 0}))

    def test_photos_and_voice(self):
        rows, unknown, _ = classroom(self.roster, [], None, Settings(), sample=True)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["Evidence"], "Photo 1 + Photo 2")
        self.assertEqual(rows[1]["Evidence"], "Photo 1 + Voice")
        self.assertEqual(rows[5]["Status"], "Review")
        self.assertEqual(unknown, 1)
        with self.assertRaises(ValueError):
            decisions(rows, range(1, 7))

    def test_duplicate_photo(self):
        self.roster[0]["face"] = json.dumps(v(0.2))
        with (
            patch(
                "src.pipelines.attendance.decode",
                return_value=np.zeros((2, 2, 3), dtype=np.uint8),
            ),
            patch(
                "src.pipelines.attendance.get_face_embeddings", return_value=[v(0.2)]
            ) as face,
        ):
            rows, _, n = classroom(
                self.roster,
                [b"one", b"one"],
                None,
                Settings(demo=False, biometrics=True),
            )
        self.assertEqual((n, face.call_count), (1, 1))
        self.assertEqual(rows[0]["Status"], "Present")
        self.assertTrue(all(r["Status"] == "Review" for r in rows[1:]))

    def test_unresolved(self):
        roster = {1: {"face_embedding": v(0.1)}, 2: {"face_embedding": v(0.2)}}
        for faces in ([v(0.15)], [v(2.0)], [v(0.1), v(0.1)]):
            hits, _, _ = match_photo(faces, roster, radius=0.2, gap=0.04)
            self.assertFalse(hits)
        sound = [0.5] * 256
        self.assertIsNone(identify_speaker(sound, {1: sound, 2: sound}, 0.7))
        self.assertEqual(identify_speaker(sound, {1: sound}, 0.7), 1)
        self.assertTrue(csv_safe(" =SUM(1,2)").startswith("'"))


class Flow(unittest.TestCase):
    def start(self):
        app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=15
        ).run()
        self.assertFalse(app.exception or app.error)
        return app

    def test_teacher_to_student(self):
        a = self.start()
        a.button[0].click().run()
        a.button[-1].click().run()
        self.assertTrue(a.button[-1].disabled)
        grid = a.dataframe[0].key
        a.session_state[grid] = {
            "edited_rows": {str(i): {"Status": "Absent"} for i in (3, 4, 5)},
            "added_rows": [],
            "deleted_rows": [],
        }
        a.run()
        self.assertFalse(a.error or a.exception)
        a.checkbox[0].check().run()
        a.button[-1].click().run()
        self.assertTrue(a.success)
        self.assertEqual(len(a.dataframe[0].value), 6)
        a.button[0].click().run()
        a.button[1].click().run()
        a.radio[0].set_value("History").run()
        self.assertFalse(a.error or a.exception)
        self.assertEqual(len(a.dataframe[0].value), 9)
        self.assertEqual(a.dataframe[0].value["Status"][0], "Present")
        self.assertEqual(
            len(self.start().session_state["demo_db"].history("demo-1")), 8
        )

    def test_tabs_and_scope(self):
        a = self.start()
        a.button[0].click().run()
        a.button[-1].click().run()
        a.selectbox[1].select(2).run()
        self.assertFalse(a.dataframe)
        for tab in ("Classes", "Records", "Attendance"):
            a.radio[0].set_value(tab).run()
            self.assertFalse(a.exception or a.error)
        a.radio[1].set_value("Manual register").run()
        a.button[-1].click().run()
        self.assertEqual(set(a.dataframe[0].value.Status), {"Review"})

    def test_incomplete_config_fails_closed(self):
        with patch.dict(
            os.environ,
            {"NEXA_MODE": "school", "SUPABASE_URL": "https://example.invalid"},
        ):
            a = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=10
            ).run()
            self.assertTrue(a.error)
            self.assertFalse(a.button)

    def test_reports(self):
        from src.screens.reports import summary

        data = summary(
            [
                dict(email=account, name="Same name", present=present)
                for account, present in [("A", 1), ("B", 0), ("A", 0)]
            ]
        )
        self.assertEqual([r["Attendance"] for r in data], ["50.0%", "0.0%"])
        a = self.start()
        a.button[0].click().run()
        a.radio[0].set_value("Records").run()
        next(r for r in a.radio if r.label == "Report").set_value(
            "Student summary"
        ).run()
        self.assertFalse(a.error or a.exception)
        self.assertIn("Attendance", a.dataframe[0].value.columns)

    def test_card_review(self):
        a = self.start()
        a.button[0].click().run()
        a.radio[1].set_value("Manual register").run()
        next(t for t in a.toggle if t.label == "Mobile review").set_value(True).run()
        next(b for b in a.button if b.label == "Review attendance").click().run()
        marks = [r for r in a.radio if r.label.startswith("Attendance for ")]
        self.assertEqual(len(marks), 6)
        for r in marks:
            r.set_value("Present")
        a.run()
        a.checkbox[0].check().run()
        self.assertFalse(a.button[-1].disabled)
        a.radio[1].set_value("Absent").run()
        self.assertTrue(a.button[-1].disabled)
        a.checkbox[0].check().run()
        a.button[-1].click().run()
        self.assertFalse(a.error or a.exception)
        self.assertEqual(a.dataframe[0].value.Status.tolist().count("Absent"), 1)


if __name__ == "__main__":
    unittest.main()
