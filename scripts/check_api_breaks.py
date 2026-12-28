"""Stop a change that would break a program that uses the public API.

It compares the API description of the base branch (``docs/openapi/api-gateway.v1.json`` in
git) with the one in the working tree. What counts as a break, and how to make one on
purpose, is written in ``docs/api/README.md``.

    python scripts/check_api_breaks.py --base origin/main
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

ROOT: Final = Path(__file__).resolve().parents[1]
SPEC: Final = "docs/openapi/api-gateway.v1.json"
ACCEPTED: Final = "docs/openapi/accepted-breaks.json"
METHODS: Final = ("get", "put", "post", "delete", "patch", "head", "options")
# A lower limit may not go up and an upper limit may not go down.
LOWER: Final = ("minimum", "exclusiveMinimum", "minLength", "minItems", "minProperties")
UPPER: Final = ("maximum", "exclusiveMaximum", "maxLength", "maxItems", "maxProperties")

# For what a caller sends, and for what comes back.
CAN: Final = {True: "can no longer be {}", False: "can be {} now"}

Schema = dict[str, Any]


class Comparison:
    """All breaks between two descriptions, each as one line."""

    def __init__(self, old: Schema, new: Schema) -> None:
        self.old, self.new = old, new
        self._open: set[tuple[bool, str, str]] = set()

    def breaks(self) -> list[str]:
        found = []
        for path, item in self.old.get("paths", {}).items():
            for method in METHODS:
                if method not in item:
                    continue
                name = f"{method.upper()} {path}"
                now = self.new.get("paths", {}).get(path, {}).get(method)
                if now is None:
                    found.append(f"{name}: the operation is gone")
                    continue
                found += [f"{name}: {line}" for line in self._operation(item[method], now)]
        return list(dict.fromkeys(found))

    # -- one operation ------------------------------------------------------

    def _operation(self, old: Schema, new: Schema) -> Iterator[str]:
        if new.get("security") and not old.get("security"):
            yield "it needs a key now"
        yield from self._parameters(old, new)
        yield from self._body(old.get("requestBody"), new.get("requestBody"))
        for status, answer in old.get("responses", {}).items():
            if not status.startswith("2"):
                continue
            now = new.get("responses", {}).get(status)
            if now is None:
                yield f"it no longer answers {status}"
                continue
            for media, content in answer.get("content", {}).items():
                if media not in now.get("content", {}):
                    yield f"answer {status} is no longer {media}"
                    continue
                after = now["content"][media].get("schema", {})
                yield from self._fits(content.get("schema", {}), after, f"answer {status}", False)

    def _parameters(self, old: Schema, new: Schema) -> Iterator[str]:
        before = {(p["in"], p["name"]): p for p in old.get("parameters", [])}
        after = {(p["in"], p["name"]): p for p in new.get("parameters", [])}
        for key, parameter in before.items():
            where = f"{key[0]} parameter {key[1]}"
            if key not in after:
                yield f"{where} is gone"
                continue
            if after[key].get("required") and not parameter.get("required"):
                yield f"{where} must be given now"
            yield from self._fits(
                parameter.get("schema", {}), after[key].get("schema", {}), where, True
            )
        for key, parameter in after.items():
            if key not in before and parameter.get("required"):
                yield f"{key[0]} parameter {key[1]} is new and must be given"

    def _body(self, old: Schema | None, new: Schema | None) -> Iterator[str]:
        if new and new.get("required") and not (old and old.get("required")):
            yield "a body must be sent now"
        for media, content in (old or {}).get("content", {}).items():
            if media not in (new or {}).get("content", {}):
                yield f"a {media} body is no longer taken"
                continue
            assert new is not None
            after = new["content"][media].get("schema", {})
            yield from self._fits(content.get("schema", {}), after, "body", True)

    # -- one schema ---------------------------------------------------------

    def _fits(self, old: Schema, new: Schema, where: str, sent: bool) -> list[str]:
        """What breaks between two schemas. ``sent``: by the caller; otherwise it is received."""
        pair = (sent, str(old.get("$ref", "")), str(new.get("$ref", "")))
        if pair[1] and pair[2]:
            if pair in self._open:
                return []
            self._open.add(pair)
            try:
                return self._variants(old, new, where, sent)
            finally:
                self._open.discard(pair)
        return self._variants(old, new, where, sent)

    def _variants(self, old: Schema, new: Schema, where: str, sent: bool) -> list[str]:
        before, after = _variants(self.old, old), _variants(self.new, new)
        # Every value that could be sent must still be taken, and every value that can come
        # back must be one that was described.
        gives, takes = (before, after) if sent else (after, before)
        if any(_anything(v) for v in takes):
            return []
        found: list[str] = []
        for given in gives:
            if _anything(given):
                return [
                    f"{where} can no longer be anything" if sent else f"{where} can be anything now"
                ]
            tries = [
                self._same(*((given, taken) if sent else (taken, given)), where, sent)
                for taken in takes
                if _kind_fits(given, taken)
            ]
            if not tries:
                found.append(f"{where} {CAN[sent].format(given.get('type'))}")
            elif all(tries):
                found += min(tries, key=len)
        return found

    def _same(self, old: Schema, new: Schema, where: str, sent: bool) -> list[str]:
        """Two schemas of one type."""
        found: list[str] = []
        if sent:
            found += _narrowed(old, new, where)
        before, after = old.get("properties", {}), new.get("properties", {})
        needed_before, needed_after = set(old.get("required", [])), set(new.get("required", []))
        for name, schema in before.items():
            inside = f"{where}.{name}"
            if name not in after:
                found.append(f"{inside} is gone")
                continue
            if not sent and name in needed_before - needed_after:
                found.append(f"{inside} may be missing now")
            found += self._fits(schema, after[name], inside, sent)
        if sent:
            found += [
                f"{where}.{n} must be given now" for n in sorted(needed_after - needed_before)
            ]
        for key, sign in (("items", "[]"), ("additionalProperties", ".*")):
            one, two = old.get(key), new.get(key)
            if isinstance(one, dict) and isinstance(two, dict):
                found += self._fits(one, two, where + sign, sent)
            elif isinstance(one, dict) and two is None and not sent:
                # A map that has names for its keys now: each must still hold what the map held.
                for name in after.keys() - before.keys():
                    found += self._fits(one, after[name], f"{where}.{name}", sent)
                if not after:
                    found.append(f"{where}{sign} can be anything now")
            elif sent and isinstance(two, dict) and two and not one:
                found.append(f"{where}{sign} can no longer be anything")
        if (
            sent
            and new.get("additionalProperties") is False
            and old.get("additionalProperties") is not False
        ):
            found.append(f"{where} refuses unknown fields now")
        return found


def _resolved(spec: Schema, schema: Schema) -> Schema:
    while "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        schema = spec["components"]["schemas"][name]
    for part in schema.get("allOf", []):
        part = _resolved(spec, part)
        schema = {
            **part,
            **{k: v for k, v in schema.items() if k != "allOf"},
            "properties": {**part.get("properties", {}), **schema.get("properties", {})},
            "required": [*part.get("required", []), *schema.get("required", [])],
        }
    return schema


def _variants(spec: Schema, schema: Schema) -> list[Schema]:
    schema = _resolved(spec, schema)
    if any_of := schema.get("anyOf") or schema.get("oneOf"):
        return [v for one in any_of for v in _variants(spec, one)]
    kinds = schema.get("type")
    return [{**schema, "type": k} for k in kinds] if isinstance(kinds, list) else [schema]


def _anything(schema: Schema) -> bool:
    return not {"type", "enum", "const", "properties"} & schema.keys()


def _kind_fits(given: Schema, taken: Schema) -> bool:
    kinds = given.get("type"), taken.get("type")
    return kinds[0] == kinds[1] or None in kinds or kinds == ("integer", "number")


def _values(schema: Schema) -> list[Any] | None:
    return [schema["const"]] if "const" in schema else schema.get("enum")


def _narrowed(old: Schema, new: Schema, where: str) -> Iterator[str]:
    before, after = _values(old), _values(new)
    if after is not None:
        gone = [v for v in before or [] if v not in after]
        if before is None:
            yield f"{where} takes only some values now"
        elif gone:
            yield f"{where} no longer takes {', '.join(map(str, gone))}"
    for keys, stricter in ((LOWER, max), (UPPER, min)):
        for key in keys:
            was, limit = old.get(key), new.get(key)
            if limit is not None and (was is None or stricter(was, limit) != was):
                yield f"{where} has a stricter {key} now: {limit}"
    for key in ("pattern", "format"):
        if new.get(key) not in (None, old.get(key)):
            yield f"{where} has another {key} now"


# ---------------------------------------------------------------------------
# From git, and the breaks made on purpose
# ---------------------------------------------------------------------------


def _git(*args: str) -> str | None:
    done = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return done.stdout if done.returncode == 0 else None


def base_commit(wanted: str) -> str | None:
    """Where this work left the base branch, or the commit before when there is no base."""
    # The commit before a push is all zeros for a new branch, and gone after a forced push.
    if wanted.strip("0") and (found := _git("merge-base", "HEAD", wanted)):
        return found.strip()
    before = _git("rev-parse", "--verify", "HEAD~1^{commit}")
    return before.strip() if before else None


def undecided(found: list[str], accepted: list[Schema], accepted_before: list[Schema]) -> list[str]:
    """Breaks without a new entry. An entry counts once: later the same break needs its own."""
    fresh = [entry for entry in accepted if entry not in accepted_before]
    agreed = {e["break"] for e in fresh if len(str(e.get("reason", "")).split()) >= 3}
    return [line for line in found if line not in agreed]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--base", default="origin/main", help="the branch or commit to compare with"
    )
    base = base_commit(parser.parse_args(argv).base)
    before = _git("show", f"{base}:{SPEC}") if base else None
    if before is None:
        print("There is no earlier API description to compare with.", file=sys.stderr)
        return 2
    assert base is not None
    new = json.loads((ROOT / SPEC).read_text(encoding="utf-8"))
    found = Comparison(json.loads(before), new).breaks()
    accepted = json.loads((ROOT / ACCEPTED).read_text(encoding="utf-8"))
    accepted_before = json.loads(_git("show", f"{base}:{ACCEPTED}") or "[]")
    left = undecided(found, accepted, accepted_before)
    for line in found:
        print(f"{'BREAK   ' if line in left else 'accepted'} {line}")
    if left:
        print(
            f"\n{len(left)} change(s) would break a program that uses the API. Keep the old way "
            f"working next to the new one, or, if it must be, add each line to {ACCEPTED} with a "
            "reason. docs/api/README.md says how."
        )
        return 1
    print(f"No undecided break against {base[:12]}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
