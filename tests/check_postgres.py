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
