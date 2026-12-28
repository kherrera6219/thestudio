/** The studio's database in an update: its safety copy, and the way back to it (upgrade.ts). */
import { composeBase } from "./factory-stack";
import type { RunResult } from "./run-command";
import { DOCKER_MS, Problem, STOP_MS, lastLines, words, type UpgradeState, type UpgradeSteps } from "./upgrade-steps";

const COPY_MS = 30 * 60_000;
/** A database that was cut off first reads its journal. */
const DATABASE_WAIT_MS = 10 * 60_000;
/** Beside the copy: what an update writes while it changes the data. */
const SPARE_BYTES = 500_000_000;

const PSQL = 'psql -X -q -At -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-postgres}"';
const RUN_SQL = `printf '%s\\n' "$2" | ${PSQL} -d "$1" -f -`;
/** Marks a line of the answer; Compose and psql print warnings in between. */
const MARK = "~";

const gigabytes = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`;

export class UpgradeDatabase {
  constructor(private readonly steps: Pick<UpgradeSteps, "stack" | "docker" | "freeBytes" | "log" | "sleep">) {}

  private async inDatabase(command: string[], timeoutMs = DOCKER_MS): Promise<RunResult> {
    return this.steps.docker([...composeBase(this.steps.stack()), "exec", "-T", "postgres", ...command], { timeoutMs });
  }

  /** Runs SQL and returns the lines it marked with `~`. */
  private async sql(database: string, script: string, timeoutMs = COPY_MS): Promise<string[]> {
    const answer = await this.inDatabase(["sh", "-c", RUN_SQL, "sh", database, script], timeoutMs);
    if (answer.code !== 0) throw new Problem(`The database refused (${lastLines(answer.output)}).`);
    return answer.output.split(/\r?\n/).filter((line) => line.startsWith(MARK)).map((line) => line.slice(MARK.length));
  }

  async start(keepContainer = false): Promise<void> {
    const started = await this.steps.docker(
      [
        ...composeBase(this.steps.stack()), "up", "-d", "--no-build", "--no-deps",
        ...(keepContainer ? ["--no-recreate"] : []), "postgres",
      ],
      { timeoutMs: STOP_MS },
    );
    if (started.code !== 0) throw new Problem(`The database did not start (${lastLines(started.output)}).`);
    const sleep = this.steps.sleep ?? ((ms: number) => new Promise((resolve) => setTimeout(resolve, ms)));
    const until = Date.now() + DATABASE_WAIT_MS;
    // Over the network: while the container prepares itself, only its own socket answers.
    while ((await this.inDatabase(["pg_isready", "-q", "-h", "localhost"])).code !== 0) {
      if (Date.now() > until) throw new Problem("The database did not become ready.");
      await sleep(2000);
    }
  }

  private async databases(): Promise<string[]> {
    return this.sql("template1", `SELECT '${MARK}' || datname FROM pg_database WHERE NOT datistemplate;`);
  }

  /** What must be the same in the copy. */
  private async contents(database: string): Promise<string> {
    const tables = await this.sql(
      database,
      `SELECT '${MARK}' || t FROM unnest(ARRAY['productions', 'studio_spend_reservations', 'studio_audit', ` +
        `'schema_migrations']) t WHERE to_regclass(t) IS NOT NULL;`,
    );
    const counts = tables.map((table) => `SELECT '${MARK}${table} ' || count(*) FROM ${table};`);
    return counts.length === 0 ? "" : (await this.sql(database, counts.join("\n"))).join(", ");
  }

  async copyDatabase(state: UpgradeState): Promise<void> {
    const { database, copy } = state;
    await this.start(true);
    const there = await this.databases();
    if (!there.includes(database)) throw new Problem(`The studio's database ${database} is not there.`);
    if (there.includes(copy)) await this.drop([copy]);

    const [size] = await this.sql("template1", `SELECT '${MARK}' || pg_database_size('${database}');`);
    const disk = await this.inDatabase(["sh", "-c", `df -Pk "\${PGDATA:-/var/lib/postgresql/data}" | awk 'NR==2{print "${MARK}" $4}'`]);
    const inDocker = Number(/^~(\d+)\s*$/m.exec(disk.output)?.[1] ?? NaN) * 1024;
    // Docker's own disk says how large it may grow, the PC's says whether it can.
    const free = Math.min(...[inDocker, this.steps.freeBytes()].filter(Number.isFinite));
    // Once for the copy, and once for an update that writes every row anew.
    const needed = Number(size) * 2 + SPARE_BYTES;
    if (free < needed) {
      throw new Problem(
        `There is not enough free disk space for the safety copy: it needs ${gigabytes(needed)} and ` +
          `${gigabytes(free)} is free. Make room, then start the app again.`,
      );
    }
    await this.sql(
      "template1",
      [
        this.disconnect(database),
        `CREATE DATABASE "${copy}" TEMPLATE "${database}" STRATEGY FILE_COPY;`,
        `REVOKE CONNECT ON DATABASE "${copy}" FROM PUBLIC;`,
      ].join("\n"),
    );
    if ((await this.contents(copy)) !== (await this.contents(database))) {
      throw new Problem("The safety copy of the data is not complete.");
    }
    this.steps.log(`the data was copied to the database ${copy}`);
  }

  private disconnect(database: string): string {
    return `SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '${database}' AND pid <> pg_backend_pid();`;
  }

  async drop(names: string[]): Promise<void> {
    const drops = names.map((name) => `DROP DATABASE IF EXISTS "${name}" WITH (FORCE);`);
    if (drops.length > 0) await this.sql("template1", drops.join("\n"));
  }

  /** The copies earlier updates left, once an update has worked. */
  async dropCopies(except: string): Promise<void> {
    const made = /_(before|failed)_update_\d{14}$/;
    await this.drop((await this.databases()).filter((name) => made.test(name) && name !== except));
  }

  /** Which updates of its layout a database has had. */
  private async layout(database: string): Promise<string> {
    const [table] = await this.sql(database, `SELECT '${MARK}' || (to_regclass('schema_migrations') IS NOT NULL);`);
    if (table !== "true") return "";
    return (await this.sql(database, `SELECT '${MARK}' || version || ' ' || checksum FROM schema_migrations ORDER BY version;`)).join("\n");
  }

  /** Puts the data as it was before the update back in its place. Returns notes for the person. */
  async swapBack({ database, copy, failed }: UpgradeState): Promise<string[]> {
    const there = await this.databases();
    const notes: string[] = [];
    if (!there.includes(copy)) {
      if (there.includes(database)) return notes; // swapped before
      throw new Problem(`Neither the studio's database ${database} nor its copy ${copy} is there.`);
    }
    if (there.includes(database)) {
      if ((await this.layout(database)) === (await this.layout(copy))) {
        // The older version can open it as it is, with everything that happened since.
        this.steps.log("the update had not changed the data");
        return notes;
      }
      notes.push(...(await this.carryOver(database, copy)));
      await this.sql("template1", `${this.disconnect(database)}\nALTER DATABASE "${database}" RENAME TO "${failed}";`);
    }
    await this.sql(
      "template1",
      `${this.disconnect(copy)}\nGRANT CONNECT ON DATABASE "${copy}" TO PUBLIC;\nALTER DATABASE "${copy}" RENAME TO "${database}";`,
    );
    this.steps.log(`the data from before the update is back; the changed data is kept as ${failed}`);
    return notes;
  }

  /** Adds to the copy what the new version wrote after it was made. Can be done again. */
  private async carryOver(newer: string, older: string): Promise<string[]> {
    const notes: string[] = [];
    const [now, before] = [await this.columns(newer), await this.columns(older)];
    /** Columns that both know. */
    const shared = (table: string) => (before[table] ?? []).filter((name) => now[table]?.includes(name));
    const fetch = (into: string, table: string, names: string[], where = "") => {
      const inner = `COPY (SELECT ${names.map((name) => `\\"${name}\\"`).join(", ")} FROM ${table}${where}) TO STDOUT`;
      return `\\copy ${into} (${list(names)}) from program '${PSQL} -d ${newer} -c "${inner}"'`;
    };
    const list = (names: string[]) => names.map((name) => `"${name}"`).join(", ");
    const temporary = (name: string, table: string) =>
      `CREATE TEMP TABLE ${name} ON COMMIT DROP AS SELECT * FROM ${table} LIMIT 0;`;

    const films = shared("productions");
    if (films.length > 0) {
      const [added, changed] = await this.newerFilms(newer, older);
      if (added > 0) {
        try {
          await this.sql(older, [
            "BEGIN;",
            temporary("newer", "productions"),
            fetch("newer", "productions", films),
            // Its spending is added with the spend record.
            films.includes("cost_actual_usd") ? "UPDATE newer SET cost_actual_usd = 0;" : "",
            `INSERT INTO productions (${list(films)}) SELECT ${list(films)} FROM newer n ` +
              "WHERE NOT EXISTS (SELECT 1 FROM productions p WHERE p.production_id = n.production_id);",
            "COMMIT;",
          ].join("\n"));
        } catch (error) {
          this.steps.log(`films of the new version could not be carried over: ${words(error)}`);
          notes.push(`${added} film(s) that were started in the new version are only in the kept copy.`);
        }
      }
      if (changed > 0) notes.push(`Changes to ${changed} film(s) in the new version are only in the kept copy.`);
    }

    const spend = shared("studio_spend_reservations");
    if (spend.length > 0) {
      await this.sql(older, [
        "BEGIN;",
        temporary("newer", "studio_spend_reservations"),
        fetch("newer", "studio_spend_reservations", spend),
        // As in a restore (studio_backup.py): a closed row is never opened, and never counts for less.
        "DELETE FROM newer n USING studio_spend_reservations r WHERE r.reservation_id = n.reservation_id " +
          "AND r.status <> 'reserved' AND NOT (n.status = 'settled' AND n.actual_usd > COALESCE(r.actual_usd, 0));",
        "UPDATE newer n SET production_id = NULL WHERE NOT EXISTS " +
          "(SELECT 1 FROM productions p WHERE p.production_id = n.production_id);",
        "UPDATE productions p SET cost_actual_usd = p.cost_actual_usd + later.usd FROM (" +
          "SELECT n.production_id, SUM(n.actual_usd - CASE WHEN r.status = 'settled' THEN COALESCE(r.actual_usd, 0) ELSE 0 END) AS usd " +
          "FROM newer n LEFT JOIN studio_spend_reservations r USING (reservation_id) WHERE n.status = 'settled' " +
          "GROUP BY n.production_id) later WHERE p.production_id = later.production_id AND later.usd > 0;",
        "DELETE FROM studio_spend_reservations r USING newer n WHERE r.reservation_id = n.reservation_id;",
        `INSERT INTO studio_spend_reservations (${list(spend)}) SELECT ${list(spend)} FROM newer;`,
        "COMMIT;",
      ].join("\n"));
    }

    const log = shared("studio_audit");
    if (log.length > 0) {
      const [last] = await this.sql(older, `SELECT '${MARK}' || COALESCE(max(seq), 0) FROM studio_audit;`);
      const newest = (database: string) =>
        this.sql(database, `SELECT '${MARK}' || hash FROM studio_audit WHERE seq = ${Number(last)};`);
      if ((await newest(newer))[0] !== (await newest(older))[0]) {
        throw new Problem("The activity log of the new version does not go on from the one before the update.");
      }
      const head = shared("studio_audit_head");
      await this.sql(older, [
        "BEGIN;",
        fetch("studio_audit", "studio_audit", log, ` WHERE seq > ${Number(last)} ORDER BY seq`),
        temporary("newer", "studio_audit_head"),
        fetch("newer", "studio_audit_head", head),
        `INSERT INTO studio_audit_head (${list(head)}) SELECT ${list(head)} FROM newer n ` +
          "WHERE n.seq > COALESCE((SELECT seq FROM studio_audit_head), 0) ON CONFLICT (only_row) DO UPDATE SET " +
          `${head.filter((name) => name !== "only_row").map((name) => `"${name}" = EXCLUDED."${name}"`).join(", ")};`,
        "COMMIT;",
      ].join("\n"));
    }
    return notes;
  }

  private async columns(database: string): Promise<Record<string, string[]>> {
    const found: Record<string, string[]> = {};
    const lines = await this.sql(
      database,
      `SELECT '${MARK}' || table_name || ' ' || column_name FROM information_schema.columns ` +
        "WHERE table_schema = 'public' AND is_generated = 'NEVER' AND table_name IN " +
        "('productions', 'studio_spend_reservations', 'studio_audit', 'studio_audit_head') ORDER BY ordinal_position;",
    );
    for (const line of lines) {
      const [table, column] = line.split(" ");
      if (/^[a-z_][a-z0-9_]*$/.test(column)) (found[table] ??= []).push(column);
    }
    return found;
  }

  /** How many films only the newer database has, and how many it changed. */
  private async newerFilms(newer: string, older: string): Promise<[number, number]> {
    const films = async (database: string) => new Map(
      (await this.sql(database, `SELECT '${MARK}' || production_id || ' ' || extract(epoch FROM updated_at) FROM productions;`))
        .map((line) => line.split(" ") as [string, string]),
    );
    const before = await films(older);
    let [added, changed] = [0, 0];
    for (const [id, at] of await films(newer)) {
      if (!before.has(id)) added += 1;
      else if (Number(at) > Number(before.get(id))) changed += 1;
    }
    return [added, changed];
  }
}
