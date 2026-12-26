"""An installed database takes over a new password, also when it is stopped half way.

``deploy/postgres/owner-password.sh`` runs in the database container before the server. Here
it runs on a real cluster that checks passwords, made with an old default one.
"""

from __future__ import annotations

import importlib
import os
import pwd
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_productions import _find_pg_bin

core = importlib.import_module("orchestrator.storage_core")
database_setup = importlib.import_module("orchestrator.database_setup")

OLD = "CHANGE_ME_local_dev_postgres_password_32chars"
NEW = "it's a \\new\\ \"one\" $1 with :'signs'"
PROGRAMS = "/usr/local/bin:/usr/sbin:/usr/bin:/bin"
RUN = f'set -euo pipefail; . "{ROOT}/deploy/postgres/owner-password.sh"; match_owner_password'


class Cluster:
    """A database folder as an installed studio has it: it outlives every server on it."""

    def __init__(self, pg_bin: Path) -> None:
        self.bin = pg_bin
        self.root = Path(tempfile.mkdtemp(prefix="studio-own-"))
        self.data = self.root / "data"
        # PostgreSQL does not run as root.
        self.user = "postgres" if os.geteuid() == 0 else None
        if self.user:
            os.chown(self.root, pwd.getpwnam("postgres").pw_uid, -1)
        (self.root / "password").write_text(OLD)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.run(
            f"initdb -N -E UTF8 --locale=C -D {self.data} -U postgres --auth-local=scram-sha-256 "
            f"--auth-host=scram-sha-256 --pwfile={self.root}/password"
        )

    def start_process(self, command: str, password: str = "") -> subprocess.Popen[bytes]:
        env = {
            "PATH": f"{self.bin}:{PROGRAMS}",
            "PGDATA": str(self.data),
            "POSTGRES_USER": "postgres",
            "POSTGRES_PASSWORD": password,
        }
        with (self.root / "log").open("ab") as log:
            return subprocess.Popen(
                ["bash", "-c", command],
                env=env,
                user=self.user,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                cwd="/",
                start_new_session=True,
            )

    def run(self, command: str, password: str = "") -> None:
        code = self.start_process(command, password).wait(timeout=60)
        assert code == 0, (self.root / "log").read_text()[-3000:]

    def start_script(self, password: str) -> None:
        self.run(RUN, password)

    def serve(self) -> None:
        options = f"-p {self.port} -c listen_addresses=127.0.0.1 -k {self.root}"
        self.run(f"pg_ctl -D {self.data} -w -o '{options}' start")

    def stop(self) -> None:
        self.run(f"pg_ctl -D {self.data} -w -m fast stop")

    def accepts(self, password: str) -> bool:
        import psycopg

        try:
            psycopg.connect(self.dsn(password)).close()
        except psycopg.OperationalError as exc:
            assert "password authentication failed" in str(exc)
            return False
        return True

    def dsn(self, password: str, user: str = "postgres") -> str:
        from psycopg.conninfo import make_conninfo

        return make_conninfo(
            host="127.0.0.1", port=self.port, user=user, dbname="postgres", password=password
        )

    def kill_all(self) -> None:
        """What a power cut does: every process on this folder ends at once."""
        mine = str(self.root).encode()
        for _ in range(100):
            found = 0
            for entry in Path("/proc").glob("[0-9]*"):
                try:
                    cwd, command = (
                        entry.joinpath("cwd").readlink(),
                        (entry / "cmdline").read_bytes(),
                    )
                except OSError:
                    continue
                if Path(cwd).is_relative_to(self.root) or mine in command:
                    found += 1
                    try:
                        os.kill(int(entry.name), signal.SIGKILL)
                    except OSError:
                        pass
            if not found:
                return self._forget_the_dead()
            time.sleep(0.02)
        raise AssertionError("the processes did not end")

    def _forget_the_dead(self) -> None:
        """Some test machines never collect ended processes, and PostgreSQL then takes the
        killed server for a running one. A container's processes are gone with it."""
        file = self.data / "postmaster.pid"
        lines = file.read_text().split() if file.exists() else []
        state = Path("/proc") / (lines[0] if lines else "none") / "stat"
        if state.exists() and state.read_text().rsplit(")", 1)[1].split()[0] == "Z":
            file.unlink()


@pytest.fixture
def cluster():
    pytest.importorskip("psycopg")
    pg_bin = _find_pg_bin()
    if pg_bin is None or not Path("/proc").is_dir():
        pytest.skip("no PostgreSQL programs here")
    made = Cluster(pg_bin)
    try:
        yield made
    finally:
        made.kill_all()
        shutil.rmtree(made.root, ignore_errors=True)


def test_an_installed_database_takes_over_the_password_in_the_settings(cluster) -> None:
    cluster.start_script(NEW)
    cluster.serve()
    assert cluster.accepts(NEW) and not cluster.accepts(OLD)
    cluster.stop()
    cluster.start_script(NEW)  # every later start does it again
    cluster.start_script("")  # and one without a password in the settings changes nothing
    cluster.serve()
    assert cluster.accepts(NEW)
    assert NEW not in (cluster.root / "log").read_text()


def test_a_new_database_is_left_to_the_image(cluster) -> None:
    for entry in cluster.data.iterdir():
        shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
    cluster.start_script(NEW)
    assert not list(cluster.data.iterdir())


def test_a_change_that_is_killed_is_done_by_the_next_start(cluster) -> None:
    # The settings already hold the new password, so whatever the database has at that
    # moment, the next start ends with the new one.
    for pause in (0.02, 0.06, 0.1, 0.15, 0.2, 0.3):
        script = cluster.start_process(RUN, NEW)
        time.sleep(pause)
        cluster.kill_all()
        script.wait(timeout=10)
    cluster.start_script(NEW)
    cluster.serve()
    assert cluster.accepts(NEW) and not cluster.accepts(OLD)


def test_the_studio_makes_its_account_with_its_own_password(cluster) -> None:
    """On a server that checks passwords, unlike the one the other tests use."""
    psycopg = pytest.importorskip("psycopg")
    cluster.serve()
    settings = SimpleNamespace(
        postgres_url=cluster.dsn(NEW, "studio_app"), migration_postgres_url=cluster.dsn(OLD)
    )
    database_setup.ensure_db_schema(settings)
    with psycopg.connect(settings.postgres_url) as conn:
        # What a caller in this account can still do to it is undone by the next start.
        conn.execute("ALTER ROLE studio_app PASSWORD 'another one'")
        conn.execute("ALTER ROLE studio_app SET search_path = nowhere")
    database_setup.ensure_db_schema(settings)
    with psycopg.connect(settings.postgres_url) as conn:
        assert conn.execute("SELECT count(*) FROM productions").fetchone() == (0,)


def test_the_account_comes_through_pgbouncer_and_the_owner_does_not(cluster) -> None:
    """The settings of deploy/docker-compose.yaml. PgBouncer starts before the account exists,
    as after an update of an installed studio."""
    psycopg = pytest.importorskip("psycopg")
    if shutil.which("pgbouncer", path=PROGRAMS) is None:
        pytest.skip("pgbouncer is not installed")
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yaml").read_text("utf-8"))
    given = compose["services"]["pgbouncer"]["environment"]
    assert given["DB_USER"] == "${POSTGRES_APP_USER:-studio_app}"
    cluster.serve()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # What the image's own start script makes of those settings.
    (cluster.root / "users").write_text('"studio_app" "app-password"\n')
    (cluster.root / "bouncer.ini").write_text(
        f"[databases]\npostgres = host=127.0.0.1 port={cluster.port} auth_user=studio_app\n"
        f"[pgbouncer]\nlisten_addr = 127.0.0.1\nlisten_port = {port}\nunix_socket_dir =\n"
        f"auth_file = {cluster.root}/users\nauth_type = {given['AUTH_TYPE']}\n"
        f"pool_mode = {given['POOL_MODE']}\nserver_login_retry = {given['SERVER_LOGIN_RETRY']}\n"
        f"min_pool_size = {given['MIN_POOL_SIZE']}\nadmin_users = postgres\n"
        f"query_wait_timeout = {given['QUERY_WAIT_TIMEOUT']}\n"
    )
    cluster.start_process(f"exec pgbouncer {cluster.root}/bouncer.ini")

    def through(user: str, password: str) -> str:
        return cluster.dsn(password, user).replace(f"port={cluster.port}", f"port={port}")

    app = through("studio_app", "app-password")
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(app, connect_timeout=5)
    database_setup.ensure_db_schema(
        SimpleNamespace(postgres_url=app, migration_postgres_url=cluster.dsn(OLD))
    )
    deadline = time.monotonic() + 10
    while True:
        try:
            with psycopg.connect(app, connect_timeout=5) as conn:
                assert conn.execute("SELECT current_user").fetchone() == ("studio_app",)
                assert conn.execute("SELECT count(*) FROM productions").fetchone() == (0,)
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    conn.execute("TRUNCATE productions")
            break
        except psycopg.OperationalError:
            assert time.monotonic() < deadline
            time.sleep(0.3)
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(through("postgres", OLD), connect_timeout=5)
