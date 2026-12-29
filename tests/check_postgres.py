"""Disposable, loopback-only PostgreSQL test. Never takes database credentials as input."""

import pgserver
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.database.db import Store, Conflict
from src.database.provision import SETUP
from src.database import student_pass
from src.database.config import Settings


def run(uri):
    import tomllib
    from psycopg import connect
    from psycopg.conninfo import make_conninfo
    from psycopg.errors import InsufficientPrivilege

    with connect(uri, autocommit=True) as admin:
        # Model a hosted project owner with CREATEROLE but no SUPERUSER.
        admin.execute("CREATE ROLE setup_owner CREATEROLE")
        admin.execute("GRANT CREATE ON DATABASE postgres TO setup_owner")
        admin.execute("SET ROLE setup_owner")
        result = admin.execute(SETUP)
        assert result.nextset()
        secret_line = result.fetchone()[0]
        password = tomllib.loads(secret_line)["NEXA_DATABASE_PASSWORD"]
        assert len(password) == 64
        from psycopg.errors import DuplicateObject

        try:
            admin.execute(SETUP)
        except DuplicateObject:
            pass
        else:
            raise AssertionError("Reprovisioning an existing app must fail")
    role_dsn = make_conninfo(uri, user="nexa_app", password=password)
    db = Store(role_dsn, local_test=True)
    db.check_schema()
    db.check_schema()
    db.register("T", "teacher@example.invalid", "Teacher", "teacher")
    sid = db.create_subject("T", "Python", "CS", "A")
    invite = db.subjects("T")[0]["invite"]
    marks = {"A": True, "B": False}
    for user in marks:
        db.register(user, user + "@example.invalid", user, "student")
        db.join(user, invite)
        db.membership("T", sid, user, "approve")
    wait = Barrier(2)

    def save(_):
        wait.wait(timeout=8)
        return db.save("T", sid, "2026-12-01", 1, marks)

    with ThreadPoolExecutor(max_workers=2) as threads:
        assert sorted(threads.map(save, range(2))) == ["already_saved", "saved"]
    try:
        db.save("T", sid, "2026-12-01", 1, {"A": True, "B": True})
        raise AssertionError("Conflict was missed")
    except Conflict:
        pass
    assert len(db.records("T", sid)) == 2
    assert db.save("T", sid, "2026-12-01", 2, marks) == "saved"
    assert len(db.history("A")) == 2
    from src.database import checkins

    day = checkins.today()
    checkins.open_window(db, "T", sid, day, 20)
    code = checkins.window(db, "T", sid, day, 20)["code"]

    def tap(_):
        wait.wait(timeout=8)
        return checkins.submit(db, "A", sid, code)[1]

    with ThreadPoolExecutor(max_workers=2) as threads:
        assert sorted(threads.map(tap, range(2))) == [False, True]
    seen = checkins.close_for_review(db, "T", sid, day, 20)
    assert seen == {"A"}
    assert checkins.student_status(db, "A")[sid][0]["submitted"] == 1
    assert checkins.student_status(db, "B") == {}
    assert db.save("T", sid, day, 20, marks, reviewed_checkins=seen) == "saved"
    assert checkins.window(db, "T", sid, day, 20) is None
    print("PASS · Concurrent check-ins counted once and finalized")
    cfg = Settings(demo=False)
    waiting = Barrier(2)

    def request(roll):
        waiting.wait(timeout=8)
        try:
            return student_pass.enroll(cfg, db, invite, "Example", roll)
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as threads:
        passes = list(filter(None, threads.map(request, ["cs-07", "CS-07"])))
    assert len(passes) == 1
    person, _, _ = student_pass.sign_in(cfg, db, passes[0])
    assert len(db.roster("T", sid, 0)) == 1
    assert len(db.roster("T", sid)) == 2
    assert db.join(person["id"], invite) == 0
    db.membership("T", sid, person["id"], "approve")
    assert len(db.roster("T", sid)) == 3
    marks[person["id"]] = True
    assert db.save("T", sid, "2026-12-02", 1, marks) == "saved"
    from src.database import face_signin
    from src.pipelines.logic import sample_vectors
    from unittest.mock import patch

    enabled = Settings(demo=False, biometrics=True)
    db.update_templates(person["id"], face=sample_vectors(0.1))
    face_token = face_signin.link(
        enabled, db, student_pass.sign_in(cfg, db, passes[0])[1]
    )
    with patch("src.database.face_signin.one_face", return_value=sample_vectors(0.13)):
        assert (
            face_signin.sign_in(enabled, db, face_token, b"photo")[0]["id"]
            == person["id"]
        )
    print("PASS · Face link and sign in with restricted database role")
    from src.database import pass_recovery as recovery

    tickets = [recovery.request(db, invite, "CS-07") for _ in range(2)]
    assert len(recovery.pending(db, "T", sid)) == 2

    def approve(ticket):
        waiting.wait(timeout=8)
        try:
            recovery.decide(db, "T", sid, ticket.reference, True)
            return ticket
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as threads:
        winners = list(filter(None, threads.map(approve, tickets)))
    assert len(winners) == 1
    assert not db.list("SELECT * FROM face_devices")
    replacement = recovery.claim(db, winners[0])
    assert student_pass.sign_in(cfg, db, replacement)[0]["id"] == person["id"]
    print("PASS · Concurrent recovery approves exactly one replacement")
    assert len(db.history(person["id"])) == 1
    db.membership("T", sid, person["id"], "remove")
    assert not db.history(person["id"])
    print("PASS · Concurrent student requests, private sign-in, approval and removal")
    db.update_templates("A", face=[0.2], gate=True)
    db.update_templates("A", remove=True)
    db.membership("A", sid, "A", "leave")
    for statement in (
        "UPDATE marks SET present=0 WHERE false",
        "DELETE FROM lectures WHERE false",
        "UPDATE people SET role='teacher' WHERE false",
        "CREATE TABLE nexa_v2.unexpected(id int)",
    ):
        try:
            with db.tx() as q:
                q(statement)
        except InsufficientPrivilege:
            continue
        raise AssertionError("App role has extra permissions")
    print(
        "PASS · Restricted login cannot overwrite marks, change roles or create tables"
    )
    print(
        "PASS · PostgreSQL concurrent save, conflicting retry, second period and history"
    )


if __name__ == "__main__":
    # Use a password-protected, loopback-only disposable database.
    import socket, subprocess, secrets

    bins = Path(pgserver.__file__).parent / "pginstall" / "bin"
    with TemporaryDirectory() as tmp:
        data = Path(tmp) / "db"
        pw = secrets.token_hex(24)
        pwpath = Path(tmp) / "pass"
        pwpath.write_text(pw)

        def call(exe, *args):
            subprocess.run(
                [str(bins / exe), "-D", str(data), *args],
                check=True,
                stdout=subprocess.DEVNULL,
            )

        call(
            "initdb",
            "-A",
            "scram-sha-256",
            "-U",
            "local_test",
            "--pwfile",
            str(pwpath),
            "--no-locale",
            "--encoding=UTF8",
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        opt = f"-h 127.0.0.1 -p {port} -c unix_socket_directories='' "
        log = Path(tmp) / "pg.log"
        try:
            call("pg_ctl", "-l", str(log), "-w", "-o", opt, "start")
        except Exception:
            print(log.read_text()[-1200:])
            raise
        try:
            run(f"postgresql://local_test:{pw}@127.0.0.1:{port}/postgres")
        finally:
            call("pg_ctl", "-w", "-m", "fast", "stop")
