"""Scripted answers for every studio role, for the free sample mode. Pure.

``answer`` reads what it needs out of the role's own prompt (the brief, the runtime, the
client's notes) and answers in the shape that role's parser takes, the same way every time.
No model is called. A role or a job without a script raises ``SampleScriptMissing``: a new
model call needs its line in ``SCRIPTS``, or sample films stop there.

Two things make the scripts useful for trying the refusals: Legal flags the invented names
in ``FLAGGED_NAMES`` wherever they appear, and real phrase screens still run as always.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any, Final

from ..sample_mode import SampleScriptMissing
from .episode import MIN_CHAPTERS, chapter_count
from .feature import DEFAULT_ACTS
from .script import MIN_SHOT_S, NARRATED_TYPES, SHORTEST_EDIT_S, fit_words

SHOT_S: Final[float] = 5.0
DEFAULT_RUNTIME_S: Final[int] = 15
# Invented names that the scripted Legal refuses, to show what a refusal looks like.
FLAGGED_NAMES: Final[dict[str, str]] = {
    "Famous Person": "real_person",
    "Example Brand": "brand",
}
_LINES: Final[tuple[str, ...]] = (
    "This is a sample film.",
    "No model made any of it.",
    "Every picture is a test pattern.",
    "Every sound is a plain tone.",
)
_CAMERAS: Final[tuple[str, ...]] = ("Slow push in", "Wide, still", "Slow pan right")
_RUNTIME: Final = re.compile(r"\b(\d{1,4})[\s-]*(seconds?|secs?|s|minutes?|mins?)\b", re.IGNORECASE)
_CLOCK: Final = re.compile(r"\b(\d{1,2}):([0-5]\d)\b")

Script = Callable[[str], dict[str, Any]]


def _between(prompt: str, start: str, end: str) -> str:
    """The text from the first ``start`` to the last ``end`` after it."""
    _before, found, rest = prompt.partition(start)
    if not found:
        raise SampleScriptMissing(f"the prompt has no {start.strip()!r} for the sample script")
    return rest.rpartition(end)[0] or rest


def _brief(prompt: str, mark: str) -> dict[str, Any]:
    """The brief a prompt carries as JSON after ``mark``."""
    decoder = json.JSONDecoder()
    at = prompt.rfind(mark)
    while at >= 0:
        try:
            found, _end = decoder.raw_decode(prompt[at + len(mark) :].lstrip())
        except json.JSONDecodeError:
            found = None
        if isinstance(found, dict):
            return found
        at = prompt.rfind(mark, 0, at)
    raise SampleScriptMissing(f"the prompt has no brief after {mark.strip()!r}")


def _producer(prompt: str) -> dict[str, Any]:
    try:
        brief = _brief(prompt, "Current brief (JSON): ")
    except SampleScriptMissing:
        brief = {}  # a very long brief is cut off in the prompt
    message = " ".join(
        _between(prompt, "\nNew message from the person:\n", "\n\nReturn only JSON").split()
    )
    wide = re.search(r"\b(16:9|wide ?screen|landscape)\b", message, re.IGNORECASE)
    ideas: dict[str, Any] = {
        "logline": message[:300],
        "synopsis": "It starts quietly. Something changes. It ends well.",
        "content_type": "narrative",
        "visual_style": "animation",
        "target_runtime_s": DEFAULT_RUNTIME_S,
        "platforms": ["youtube" if wide else "youtube_shorts"],
        "tone": "calm and friendly",
        "audience": "anyone trying the studio",
        "characters": [
            {"name": "Pip", "description": "a small round robot", "voice": "bright and slow"}
        ],
        "locations": ["quiet harbor"],
    }
    updates = {key: value for key, value in ideas.items() if not brief.get(key)}
    if length := _RUNTIME.search(message):
        minutes = length[2].lower().startswith("m")
        updates["target_runtime_s"] = max(1, int(length[1]) * (60 if minutes else 1))
    return {
        "reply": "Sample mode: I filled in the brief from your idea. Check it, then lock it.",
        "brief_updates": updates,
        "questions": [],
    }


def _legal(prompt: str) -> dict[str, Any]:
    material = _between(prompt, "MATERIAL:\n", "\n\nReturn only JSON").lower()
    return {
        "flags": [
            {"kind": kind, "name": name, "reason": "A name the sample Legal always refuses."}
            for name, kind in FLAGGED_NAMES.items()
            if name.lower() in material
        ]
    }


def _film_rights(_prompt: str) -> dict[str, Any]:
    """Sample clips are plain cards, so there is nothing in them to flag."""
    return {"flags": []}


def _creative_plan(prompt: str) -> dict[str, Any]:
    brief = _brief(prompt, "BRIEF: ")
    return {
        "vision": f"A plain, friendly telling of: {brief['logline']}",
        "beats": [
            {"title": "Opening", "purpose": "Show where we are", "share": 0.3},
            {"title": "Middle", "purpose": "Something changes", "share": 0.4},
            {"title": "Ending", "purpose": "Leave the viewer smiling", "share": 0.3},
        ],
        "pacing": "Even and unhurried.",
    }


def _style_guide(prompt: str) -> dict[str, Any]:
    brief = _brief(prompt, "BRIEF: ")
    return {
        "palette": "soft blue, warm orange",
        "lighting": "even daylight",
        "camera": "35 mm, slow moves",
        "texture": "clean and flat",
        "characters": {c["name"]: "round body, one blue eye" for c in brief["characters"]},
        "locations": dict.fromkeys(brief["locations"], "calm water, wooden pier"),
        "avoid": ["lens flare"],
    }


def _audience(_prompt: str) -> dict[str, Any]:
    return {
        "hook": "Open on the character, moving.",
        "pacing": "Change the picture every five seconds.",
        "notes": ["Keep the captions short."],
    }


def _publishing(prompt: str) -> dict[str, Any]:
    listed = _between(prompt, "\nPLATFORMS:\n", "\n\nBRIEF: ")
    text = "A sample film made of test patterns. Follow for the next one."
    return {
        "audience": "People who try out the studio.",
        "titles": [
            {"title": "A Film of Test Patterns", "why": "It says what it is."},
            {"title": "What Is Behind These Colors?", "why": "It makes people curious."},
        ],
        "posts": [
            {"platform": key, "description": text, "hashtags": ["#testpattern", "#samplefilm"]}
            for key in re.findall(r"^- (\w+) \(", listed, re.MULTILINE)
        ],
        "searches": ["test pattern film"],
    }


def _research(_prompt: str) -> dict[str, Any]:
    return {
        "facts": [{"fact": "Water covers most of the Earth.", "source": "theStudio sample"}],
        "cautions": [],
    }


def _outline(prompt: str) -> dict[str, Any]:
    logline = _brief(prompt, "BRIEF:")["logline"]
    runtime = re.search(r"runtimes must add up to (\d+) seconds", prompt)
    count = chapter_count(float(runtime[1])) if runtime else MIN_CHAPTERS
    return {
        "chapters": [
            {"title": f"Part {n}", "summary": f"Part {n} of: {logline}", "runtime_s": 1}
            for n in range(1, count + 1)
        ]
    }


def _act_outline(prompt: str) -> dict[str, Any]:
    logline = _brief(prompt, "BRIEF:")["logline"]
    runtime = re.search(r"runtimes must add up to (\d+) seconds", prompt)
    total = float(runtime[1]) if runtime else 1800.0
    acts = []
    for title, share in DEFAULT_ACTS:
        seconds = total * share
        acts.append(
            {
                "title": title,
                "summary": f"{title} of: {logline}",
                "runtime_s": seconds,
                "sequences": [
                    {"title": f"{title}, part {n}", "summary": logline, "runtime_s": 1}
                    for n in range(1, chapter_count(seconds) + 1)
                ],
            }
        )
    return {"acts": acts}


def _writer(prompt: str) -> dict[str, Any]:
    brief = _brief(prompt, "\nBRIEF:")
    target = re.search(r"Target runtime: (\d+) seconds", prompt)
    runtime = max(MIN_SHOT_S, float(target[1])) if target else float(DEFAULT_RUNTIME_S)
    count = max(1, round(runtime / SHOT_S))
    seconds = round(runtime / count, 3)
    names = [c["name"] for c in brief["characters"][:1]]
    narrated = brief["content_type"] in NARRATED_TYPES
    # A rewrite shows that the notes arrived: they stand in the last shot.
    noted = re.search(r"^CLIENT NOTES: (.+)$", prompt, re.MULTILINE)
    wish = str(json.loads(noted[1])) if noted else ""
    shots = []
    for n in range(count):
        line = fit_words(_LINES[n % len(_LINES)], seconds)
        # The narrator takes every shot of a narrated piece, and every second one elsewhere.
        spoken = "narration" if narrated or n % 2 else "dialogue"
        shots.append(
            {
                "description": f"Beat {n + 1} of {count}: {str(brief['logline'])[:300]}",
                "duration_s": seconds,
                "style": brief["visual_style"],
                "characters": names,
                "location": (brief["locations"] or [""])[0],
                "dialogue": "",
                "narration": "",
                "camera": _CAMERAS[n % len(_CAMERAS)],
                "vfx": False,
                spoken: line,
            }
        )
    if wish:
        shots[-1]["description"] += f" Now with this change: {wish[:300]}"
    return {
        "scenes": [
            {"title": f"Scene {at // 2 + 1}", "shots": shots[at : at + 2]}
            for at in range(0, count, 2)
        ]
    }


def _script_review(_prompt: str) -> dict[str, Any]:
    return {"approved": True, "notes": []}


def _fact_check(_prompt: str) -> dict[str, Any]:
    return {"claims": []}


def _rewrite(prompt: str) -> dict[str, Any]:
    return {"prompt": f"{_between(prompt, 'PROMPT: ', chr(10) + 'REFUSAL: ')} Kept simple."}


def _flow_plan(_prompt: str) -> dict[str, Any]:
    return {"shots": []}


def _cut_check(prompt: str) -> dict[str, Any]:
    cuts = re.findall(r"^CUT (\d+), from shot", prompt, re.MULTILINE)
    return {"cuts": [{"cut": int(n), "verdict": "flows", "why": "It runs on."} for n in cuts]}


def _art_review(_prompt: str) -> dict[str, Any]:
    scores = {"matches_description": 8, "matches_style": 8, "image_quality": 8}
    return {"scores": scores, "issues": [], "fix": "", "verdict": "pass"}


def _own_picture(prompt: str) -> dict[str, Any]:
    style = "as the style reference" in prompt
    words = "flat shapes and soft blue light" if style else "drawn as in the picture"
    return {"flags": [], "description": words}


def _creative_qc(_prompt: str) -> dict[str, Any]:
    scores = {"brief_match": 8, "continuity": 8, "visual_quality": 8, "safety": 10}
    return {"scores": scores, "issues": [], "fix": "", "verdict": "pass"}


def _sound_spotting(prompt: str) -> dict[str, Any]:
    """A background, and one sound half a second into the clip."""
    shot = re.search(r"^Shot (\S+):", prompt, re.MULTILINE)
    where = f"shot {shot[1]}" if shot else "a shot"
    return {
        "background": f"the quiet room of {where}",
        "moments": [{"at_s": 0.5, "sound": f"the tone of {where}", "seconds": 0.5}],
    }


def _compare_notes(_prompt: str) -> dict[str, Any]:
    """The reviewers agree with each other, so their own fixes stand."""
    return {
        "summary": "Every clip was compared with the others. The pictures are test patterns.",
        "between_shots": [],
        "fixes": [],
    }


def _mix_review(_prompt: str) -> dict[str, Any]:
    return {"scores": {"edit": 8, "captions": 8}, "notes": []}


def _final_review(_prompt: str) -> dict[str, Any]:
    return {
        "verdict": "ready",
        "summary": "Every step of the studio ran. The pictures are test patterns.",
        "notes": [],
    }


def _change_plan(prompt: str) -> dict[str, Any]:
    """The client's notes, each as one change to the shot it names (or to the first one)."""
    listed = _between(prompt, "\nSHOTS:\n", "\n\nCLIENT NOTES:\n")
    shots = [json.loads(line) for line in listed.splitlines()]
    in_cut = [s for s in shots if not s.get("left_out")] or shots
    changes = []
    for raw in _between(prompt, "\n\nCLIENT NOTES:\n", "\n\nReturn only JSON").splitlines():
        note = raw.removeprefix("- ").strip()
        if not note:
            continue
        words = note.lower()
        shot = _named_shot(note, in_cut)
        change: dict[str, Any] = {"kind": "shot", "shot": shot["shot"], "change": note[:200]}
        if re.search(r"\b(music|score)\b", words):
            change = {"kind": "music", "music": note[:300], "change": note[:200]}
        elif re.search(r"\b(leave out|drop|remove) (this |the |that )?shot\b", words):
            change["kind"] = "leave_out"
        elif "shorter" in words:
            change["duration_s"] = max(SHORTEST_EDIT_S, round(float(shot["length_s"]) * 0.7, 2))
        else:
            change["description"] = f"{shot['description']} Now with this change: {note[:300]}"
        changes.append(change)
    return {"changes": changes, "not_possible": []}


def _named_shot(note: str, shots: list[dict[str, Any]]) -> dict[str, Any]:
    for shot in sorted(shots, key=lambda s: -len(s["shot"])):
        if re.search(rf"(?<![\w-]){re.escape(shot['shot'])}(?![\w-])", note, re.IGNORECASE):
            return shot
    if clock := _CLOCK.search(note):
        at = int(clock[1]) * 60 + int(clock[2])
        for shot in shots:
            start = shot.get("starts_at_s")
            if start is not None and start <= at < start + float(shot["length_s"]):
                return shot
    return shots[0]


# Every model call of the studio: what it is for, who makes it and the scripted answer.
def _translation(prompt: str) -> dict[str, Any]:
    lines = json.loads(prompt.split("LINES: ", 1)[1].split("\n", 1)[0])
    return {"lines": [{"id": x["id"], "text": f"[{x['text']}]"} for x in lines]}


def _panels(prompt: str) -> dict[str, Any]:
    shots = json.loads(prompt.split("SHOTS: ", 1)[1].split("\n", 1)[0])
    return {
        "shots": [
            {
                "id": shot["id"],
                "panels": [
                    f"It starts: {shot['description'][:200]}",
                    *["It goes on in the middle of the picture"] * (shot["usual_panels"] - 2),
                    "It is over and leads to what comes next",
                ],
                "voice": "Pip: bright and calm" if shot.get("dialogue") else "",
                "sound": "Water and a light wind",
                "music": "A quiet tone",
                "setting": "A plain harbor wall and calm water",
                "setting_matters": number == 0,
            }
            for number, shot in enumerate(shots)
        ]
    }


SCRIPTS: Final[dict[str, tuple[str, Script]]] = {
    "studio producer intake": ("STUDIO-01-PRODUCER", _producer),
    "studio rights review": ("STUDIO-30-LEGAL", _legal),
    "studio creative plan rights review": ("STUDIO-30-LEGAL", _legal),
    "studio script rights review": ("STUDIO-30-LEGAL", _legal),
    "studio prompt rights review": ("STUDIO-30-LEGAL", _legal),
    "studio film rights review": ("STUDIO-30-LEGAL", _film_rights),
    "studio change rights review": ("STUDIO-30-LEGAL", _legal),
    "studio shot rights review": ("STUDIO-30-LEGAL", _legal),
    "studio creative plan": ("STUDIO-02-DIRECTOR", _creative_plan),
    "studio style guide": ("STUDIO-09-PRODUCTION-DESIGNER", _style_guide),
    "studio audience advice": ("STUDIO-38-AUDIENCE", _audience),
    "studio publishing advice": ("STUDIO-38-AUDIENCE", _publishing),
    "studio publishing rights review": ("STUDIO-30-LEGAL", _legal),
    "studio research": ("STUDIO-08-RESEARCHER", _research),
    "studio fact check": ("STUDIO-08-RESEARCHER", _fact_check),
    "studio script writing": ("STUDIO-03-HEAD-WRITER", _writer),
    "studio episode outline": ("STUDIO-03-HEAD-WRITER", _outline),
    "studio feature outline": ("STUDIO-03-HEAD-WRITER", _act_outline),
    "studio shot panels": ("STUDIO-13-STORYBOARD", _panels),
    "studio script review": ("STUDIO-04-SCRIPT-EDITOR", _script_review),
    "studio prompt rewrite": ("STUDIO-14-DP", _rewrite),
    "studio art review": ("STUDIO-10-ART-REVIEWER", _art_review),
    "studio own picture review": ("STUDIO-30-LEGAL", _own_picture),
    "studio translation": ("STUDIO-28-TITLES", _translation),
    "studio flow plan": ("STUDIO-15-CONTINUITY", _flow_plan),
    "studio cut check": ("STUDIO-15-CONTINUITY", _cut_check),
    "studio creative qc": ("STUDIO-36-CREATIVE-QC", _creative_qc),
    "studio compare notes": ("STUDIO-36-CREATIVE-QC", _compare_notes),
    "studio sound spotting": ("STUDIO-25-SOUND-EFFECTS", _sound_spotting),
    "studio mix review": ("STUDIO-22-MIX-REVIEWER", _mix_review),
    "studio director review": ("STUDIO-02-DIRECTOR", _final_review),
    "studio change plan": ("STUDIO-02-DIRECTOR", _change_plan),
}


def answer(agent_id: str, call_context: str, prompt: str) -> dict[str, Any]:
    """The scripted answer of one role for one job."""
    owner, script = SCRIPTS.get(call_context, ("", None))
    if script is None or owner != agent_id:
        raise SampleScriptMissing(
            f"sample mode has no scripted answer for {agent_id or 'an unnamed role'} "
            f"on {call_context!r}; add one to studio/sample_script.py"
        )
    return script(prompt)
