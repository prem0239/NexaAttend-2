"""Disposable, loopback-only PostgreSQL test. Never takes database credentials as input."""

import pgserver
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.database.db import Store, Conflict


def run(uri):
    db = Store(uri, local_test=True)
    db.init_schema()
    db.init_schema()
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
