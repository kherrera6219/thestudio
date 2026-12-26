"""An update of the installed app that does not work ends on the version from before.

The app's own code (``electron/upgrade.ts``) runs against a real PostgreSQL with the studio's
real migrations and records. Only ``docker`` is a stand-in (``tests/fixtures/upgrade``).
Version 2.5.0 works, 2.6.0 changes the data in a way 2.5.0 can't read and then does not start.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_productions import pg_dsn  # noqa: F401

audit = importlib.import_module("orchestrator.storage_audit")
core = importlib.import_module("orchestrator.storage_core")
migrations = importlib.import_module("orchestrator.migrations")
sp = importlib.import_module("orchestrator.storage_productions")
spend = importlib.import_module("orchestrator.storage_spend")

HERE = ROOT / "tests" / "fixtures" / "upgrade"
CONSOLE = ROOT / "apps" / "mission-control"
OLD, GOOD, BROKEN = "2.4.0", "2.5.0", "2.6.0"
BREAKING = """
DROP TRIGGER studio_spend_name_production ON studio_spend_reservations;
ALTER TABLE productions RENAME COLUMN title TO name;
ALTER TABLE productions ADD COLUMN mood TEXT NOT NULL DEFAULT 'calm';
ALTER TABLE studio_spend_reservations ADD COLUMN currency TEXT NOT NULL DEFAULT 'usd';
"""
# What a version's orchestrator does when its container starts.
STUDIO = """
import importlib, os, sys
from pathlib import Path
import psycopg
sys.path[:0] = {paths!r}
version, home, dsn = sys.argv[1], {home!r}, {dsn!r}
script = Path(home) / f"start-{{version}}.py"
if not script.exists():
    # Loading the studio takes a second: not when its data is up to date already.
    wanted = sorted(p.name for p in Path(home, f"migrations-{{version}}").glob("V*.sql"))
    with psycopg.connect(dsn) as conn:
        there = conn.execute("SELECT to_regclass('schema_migrations')").fetchone()[0]
        if there and wanted == sorted(
            name for (name,) in conn.execute("SELECT name FROM schema_migrations")
        ):
            sys.exit(0)
from types import SimpleNamespace
core = importlib.import_module("orchestrator.storage_core")
migrations = importlib.import_module("orchestrator.migrations")
spend = importlib.import_module("orchestrator.storage_spend")
audit = importlib.import_module("orchestrator.storage_audit")
settings = SimpleNamespace(migration_postgres_url=dsn, postgres_url=dsn, db_pool_min_size=1,
                           db_pool_max_size=2, object_storage_enabled=False)
setup = importlib.import_module("orchestrator.database_setup")
migrations.apply_migrations(settings, migrations_dir=Path(home) / f"migrations-{{version}}",
                            copy_first=setup.copy_before_update)
if script.exists():
    core.init_connection_pool(settings)
    exec(script.read_text())
"""
# The broken version closes an open job, spends, logs it and makes a film before it fails.
WORK_THEN_FAIL = """
with core.get_connection() as conn, conn.cursor() as cur:
    cur.execute("SELECT 1 FROM studio_audit WHERE action = 'newer_work'")
    if cur.fetchone() is None:
        cur.execute("UPDATE studio_spend_reservations SET status = 'settled', actual_usd = 2.5 "
                    "WHERE purpose = 'open'")
        cur.execute("UPDATE productions SET cost_actual_usd = cost_actual_usd + 2.5 WHERE name = 'Paper Boat'")
        cur.execute("INSERT INTO productions (production_id, name, cost_actual_usd) VALUES ('newer', 'Newer', 1.5)")
        cur.execute("INSERT INTO studio_spend_reservations (reservation_id, production_id, purpose, "
                    "amount_usd, actual_usd, status, period, production_ref, production_title) "
                    "VALUES ('newer-1', 'newer', 'x', 1.5, 1.5, 'settled', %s, 'newer', 'Newer')",
                    (spend.current_period(),))
        audit.append(cur, "newer_work")
raise SystemExit("this version is broken")
"""


@pytest.fixture(scope="module")
def app_code(tmp_path_factory) -> Path:
    """The app's update code as one file for Node."""
    out = tmp_path_factory.mktemp("upgrade") / "app.js"
    esbuild = CONSOLE / "node_modules" / "esbuild" / "lib" / "main.js"
    if not esbuild.is_file() or shutil.which("node") is None:
        pytest.skip("the console's packages are not installed (npm ci in apps/mission-control)")
    build = (
        f"require({json.dumps(str(esbuild))}).buildSync({{entryPoints: "
        f"[{json.dumps(str(HERE / 'app.ts'))}], outfile: {json.dumps(str(out))}, "
        "bundle: true, platform: 'node', format: 'cjs', logLevel: 'error'})"
    )
    subprocess.run(["node", "-e", build], check=True)
    return out


class Pc:
    """A PC with the older version installed, a film, some spending and an activity log."""

    def __init__(self, home: Path, admin: str, app_code: Path) -> None:
        self.home, self.admin, self.app_code = home, admin, app_code
        self.database = f"studio_desktop_{os.getpid()}"
        self.dsn = f"{admin} dbname={self.database}"
        self.settings = SimpleNamespace(
            migration_postgres_url=self.dsn,
            postgres_url=self.dsn,
            db_pool_min_size=1,
            db_pool_max_size=4,
            object_storage_enabled=False,
        )
        self.docker = home / "docker"
        self.data = home / "data"
        for folder in (self.docker, self.data):
            folder.mkdir()
        shutil.copy(HERE / "docker_stand_in.py", self.docker / "docker")
        (self.docker / "docker").chmod(0o755)
        paths = [str(ROOT), str(ROOT / "shared_runtime"), str(ROOT / "services" / "orchestrator")]
        (home / "studio.py").write_text(STUDIO.format(paths=paths, home=str(home), dsn=self.dsn))
        images, tags = {}, {}
        for version in (OLD, GOOD, BROKEN):
            shutil.copytree(migrations._migration_dir(), home / f"migrations-{version}")
            deploy = home / f"app-{version}" / "deploy"
            deploy.mkdir(parents=True)
            (deploy.parent / "installer.exe").write_text(version)
            for name in ("docker-compose.yaml", "docker-compose.installer.yaml"):
                (deploy / name).write_text(f"# {version}\n")
            for service in ("orchestrator", "api-gateway"):
                image = f"sha256:{service}-{version}"
                images[image] = {"org.opencontainers.image.version": version}
                tags[f"registry/thestudio-{service}:v{version}"] = image
        (home / f"migrations-{BROKEN}" / "V900_breaking.sql").write_text(BREAKING)
        (home / f"start-{BROKEN}.py").write_text(WORK_THEN_FAIL)
        world = {"images": images, "tags": tags, "containers": {}, "made": 0}
        (self.docker / "world.json").write_text(json.dumps(world))
        self.env = self.data / "backend.env"
        self.env.write_text(f"POSTGRES_DB={self.database}\nPOSTGRES_PASSWORD=old\nMINE=kept\n")

    def start(self, version: str, *flags: str, kill: str = "") -> dict[str, Any] | None:
        """Start the app of a version. None when it was killed on the way."""
        import psycopg

        server = psycopg.conninfo.conninfo_to_dict(self.admin)
        env = {
            **os.environ,
            "PATH": f"{self.docker}{os.pathsep}{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
            "FAKE_DOCKER": str(self.docker),
            "FAKE_STUDIO": str(self.home / "studio.py"),
            "FAKE_KILL": kill,
            "PGHOST": str(server["host"]),
            "PGPORT": str(server.get("port", 5432)),
            "PGUSER": str(server["user"]),
        }
        if "password" in server:
            env["PGPASSWORD"] = str(server["password"])
        (self.docker / "killed").unlink(missing_ok=True)
        ran = subprocess.run(
            ["node", str(self.app_code), str(self.home), version, *flags],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if kill:
            assert (self.docker / "killed").exists(), f"never came by: {kill}\n{ran.stderr}"
            assert ran.returncode != 0
            return None
        assert ran.returncode == 0, ran.stderr
        self.said = ran.stderr
        return json.loads(ran.stdout)

    def running(self) -> str | None:
        ready = self.docker / "ready.json"
        return json.loads(ready.read_text())["version"] if ready.exists() else None

    def calls(self) -> list[str]:
        return (self.docker / "calls.log").read_text().splitlines()

    def databases(self) -> list[str]:
        """The studio's databases, without the time in their names."""
        import psycopg

        with psycopg.connect(self.admin, autocommit=True) as conn:
            rows = conn.execute(
                "SELECT datname FROM pg_database WHERE starts_with(datname, %s) ORDER BY 1",
                (self.database[:30],),
            ).fetchall()
        return [name.removeprefix(self.database[:30])[:14] for (name,) in rows]

    def drop_databases(self) -> None:
        import psycopg

        with psycopg.connect(self.admin, autocommit=True) as conn:
            for (name,) in conn.execute(
                "SELECT datname FROM pg_database WHERE starts_with(datname, %s)",
                (self.database[:30],),
            ).fetchall():
                conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')

    def query(self, sql: str) -> list[Any]:
        import psycopg

        with psycopg.connect(self.dsn, autocommit=True) as conn:
            return conn.execute(sql).fetchall()


@pytest.fixture(scope="module")
def installed(pg_dsn, tmp_path_factory, app_code):
    """The PC of every test, made once. Each test starts from a copy of it."""
    import psycopg

    home = tmp_path_factory.mktemp("pc")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("APPROVAL_HMAC_SECRET", "a-secret-of-this-test")
        patch.setenv("STUDIO_BACKUP_DIR", str(home / "backups"))
        patch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
        pc = Pc(home, pg_dsn, app_code)
        pc.drop_databases()
        with psycopg.connect(pg_dsn, autocommit=True) as admin:
            admin.execute(f"CREATE DATABASE {pc.database}")
        core.close_connection_pool()
        assert pc.start(OLD)["result"] == "started"
        core.init_connection_pool(pc.settings)
        film = sp.create_production(None, title="Paper Boat", tier="short", brief={})
        pc.film = film["production_id"]
        paid = spend.reserve_text(None, pc.film, 4, purpose="paid")["reservation_id"]
        assert spend.settle_text(None, paid, 4)
        spend.reserve_text(None, pc.film, 3, purpose="open")
        audit.record(pc.settings, "test_entry")
        core.close_connection_pool()
        model = f"model_of_{pc.database}"
        with psycopg.connect(pg_dsn, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {model}")
            admin.execute(f"CREATE DATABASE {model} TEMPLATE {pc.database}")
        for folder in (pc.docker, pc.data):
            shutil.copytree(folder, folder.with_name(f"{folder.name}-model"))
        yield pc, model
        pc.drop_databases()
        with psycopg.connect(pg_dsn, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {model}")


@pytest.fixture
def pc(installed):
    import psycopg

    pc, model = installed
    pc.drop_databases()
    with psycopg.connect(pc.admin, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {pc.database} TEMPLATE {model}")
    for folder in (pc.docker, pc.data):
        shutil.rmtree(folder)
        shutil.copytree(folder.with_name(f"{folder.name}-model"), folder)
    breaking = pc.home / f"migrations-{BROKEN}" / "V900_breaking.sql"
    breaking.write_text(BREAKING)
    yield pc
    core.close_connection_pool()


def _old_version_has_everything(pc: Pc, *, newer_work: bool = True) -> None:
    """The older app opens its data, and no money or decision is missing from it."""
    assert pc.running() == OLD
    env = pc.env.read_text()
    assert f"POSTGRES_PASSWORD=for-{OLD}\n" in env and "MINE=kept\n" in env
    assert [line for line in env.splitlines() if line.startswith("SINCE_")] == ["SINCE_2_4_0=1"]
    migrations.apply_migrations(pc.settings)
    core.init_connection_pool(pc.settings)
    try:
        film = sp.get_production(None, pc.film)
        assert film["title"] == "Paper Boat"
        month = spend.spend_summary(None)
        if newer_work:
            assert (month["settled_usd"], month["reserved_usd"]) == (8, 0)
            assert film["cost_actual_usd"] == 6.5
            # Its title is in a column the older version does not have, so it can't be read there.
            assert sp.get_production(None, "newer") is None
            assert ("newer-1", None) in pc.query(
                "SELECT reservation_id, production_id FROM studio_spend_reservations"
            )
        else:
            assert (month["settled_usd"], month["reserved_usd"]) == (4, 3)
        checked = audit.verify(pc.settings)
        assert checked["state"] == "verified", checked
        actions = [row[0] for row in pc.query("SELECT action FROM studio_audit ORDER BY seq")]
        assert "test_entry" in actions and ("newer_work" in actions) == newer_work
        audit.record(pc.settings, "goes_on")
        assert audit.verify(pc.settings)["state"] == "verified"
    finally:
        core.close_connection_pool()


def test_a_working_update_keeps_the_data_and_one_copy(pc) -> None:
    done = pc.start(GOOD)
    assert (done["result"], done["updated"]) == ("started", True)
    assert pc.running() == GOOD and "SINCE_2_5_0=1" in pc.env.read_text()
    assert pc.databases() == ["", "_before_update"]
    # The images of the older version were kept before anything changed.
    calls = pc.calls()
    kept = next(
        n for n, call in enumerate(calls) if call.startswith("tag ") and "before-update" in call
    )
    assert kept < next(n for n, call in enumerate(calls) if call.startswith("stop "))
    # The same app again does nothing special.
    assert pc.start(GOOD)["updated"] is False
    assert pc.databases() == ["", "_before_update"]


def test_a_broken_update_ends_on_the_older_version_with_its_data(pc) -> None:
    done = pc.start(BROKEN)
    assert done["result"] == "went_back", (done, pc.said)
    assert done["from"]["version"] == OLD
    assert "1 film(s)" in done["notes"][0]
    assert Path(done["installer"]).read_text() == OLD
    _old_version_has_everything(pc)
    # The changed data stays, and holds the film that could not come along.
    assert pc.databases() == ["", "_failed_update"]

    # The next start of the new app does not try again by itself.
    before = len(pc.calls())
    assert pc.start(BROKEN)["result"] == "went_back"
    assert not any("exec" in call for call in pc.calls()[before:]) and pc.running() == OLD
    # When the person asks for it, it does, and once that works it clears up.
    (pc.home / f"start-{BROKEN}.py").rename(pc.home / "later.py")
    assert pc.start(BROKEN, "again")["updated"] is True
    (pc.home / "later.py").rename(pc.home / f"start-{BROKEN}.py")
    assert pc.databases() == ["", "_before_update"] and pc.running() == BROKEN


def test_an_update_that_fails_before_it_changed_the_data_loses_nothing_since(pc) -> None:
    (pc.home / f"migrations-{BROKEN}" / "V900_breaking.sql").write_text("SELECT 1/0;")
    done = pc.start(BROKEN)
    assert done["result"] == "went_back" and done["notes"] == []
    # The older version goes on in the very same database.
    assert pc.databases() == ["", "_before_update"]
    _old_version_has_everything(pc, newer_work=False)


def test_the_power_goes_before_anything_changed(pc) -> None:
    assert pc.start(GOOD, kill="+FILE_COPY") is None
    # Whatever is started next works: the new version, or the older one again.
    done = pc.start(GOOD)
    assert done["result"] == "started" and pc.running() == GOOD
    assert pc.databases() == ["", "_before_update"]


@pytest.mark.parametrize(
    "moment",
    [
        "+up -d --no-build --remove-orphans",  # the new version has just changed the data
        "+UPDATE newer n",  # the spending is in the copy already
        "+_failed_update",  # the changed data has its new name, the copy still has its own
        "+GRANT CONNECT",
    ],
)
def test_the_power_goes_while_it_goes_back(pc, moment) -> None:
    assert pc.start(BROKEN, kill=moment) is None
    done = pc.start(BROKEN)
    assert done["result"] == "went_back", (done, pc.said)
    _old_version_has_everything(pc)
    assert pc.databases() == ["", "_failed_update"]


def test_a_pc_that_always_goes_down_in_the_update_gets_the_older_version(pc) -> None:
    for _ in range(3):
        assert pc.start(BROKEN, kill="up -d --no-build --remove-orphans") is None
    done = pc.start(BROKEN)
    assert done["result"] == "went_back" and "cut off 3 times" in done["reason"]
    assert pc.running() == OLD


def test_a_full_disk_stops_the_update_before_it_begins(pc) -> None:
    done = pc.start(GOOD, "full")
    assert done["result"] == "kept_old" and "not enough free disk space" in done["reason"]
    assert done["state"] is None and pc.databases() == [""]
    _old_version_has_everything(pc, newer_work=False)


def test_without_a_connection_the_older_services_never_stop(pc) -> None:
    done = pc.start(GOOD, "offline")
    assert done["result"] == "kept_old" and "could not be downloaded" in done["reason"]
    assert not any(call.startswith("stop ") for call in pc.calls())
    _old_version_has_everything(pc, newer_work=False)


def test_going_back_that_fails_keeps_every_copy_and_goes_on_later(pc) -> None:
    script = pc.home / f"start-{OLD}.py"
    script.write_text("raise SystemExit('the older one fails too')")
    done = pc.start(BROKEN)
    assert done["result"] == "failed" and done["state"]["phase"] == "stuck"
    assert "did not start either" in done["reason"]
    assert any("safety" in line for line in done["kept"])
    assert pc.databases() == ["", "_failed_update"]
    script.unlink()
    assert pc.start(BROKEN)["result"] == "went_back"
    _old_version_has_everything(pc)


def test_the_older_app_installed_again_half_way_gets_its_data_back(pc) -> None:
    assert pc.start(BROKEN, kill="+up -d --no-build --remove-orphans") is None
    done = pc.start(OLD)
    assert done["result"] == "started" and done["state"] is None
    assert pc.running() == OLD
    assert pc.query("SELECT count(*) FROM productions WHERE title = 'Paper Boat'") == [(1,)]


def test_the_first_update_uses_what_the_installer_kept(pc) -> None:
    """The version before this feature left no files of its own; the installer saves them."""
    shutil.move(pc.data / "upgrade" / "good", pc.data / "upgrade" / "installed")
    installed = pc.data / "upgrade" / "installed"
    (installed / "build.json").unlink()
    (installed / "version.txt").write_text(f"{OLD}\r\n")
    done = pc.start(BROKEN)
    assert done["result"] == "went_back" and Path(done["installer"]).read_text() == OLD
    _old_version_has_everything(pc)


def test_without_the_older_files_the_data_still_goes_back(pc) -> None:
    shutil.rmtree(pc.data / "upgrade" / "good")
    done = pc.start(BROKEN)
    assert done["result"] == "failed" and f"files to start version {OLD}" in done["reason"]
    # Installing the older version again is all it takes.
    assert pc.start(OLD)["result"] == "started"
    assert pc.query("SELECT count(*) FROM productions WHERE title = 'Paper Boat'") == [(1,)]
