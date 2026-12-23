"""How each studio role changes its approach with the kind of production. Pure.

A persona (``personas.py``) is the same on every job. This module adds what differs between
an ad, an explainer or a music video (``TYPE_GUIDANCE``), and between lifelike, stylized and
animated pictures (``STYLE_GUIDANCE``). ``guidance`` turns both into the lines a role's prompt
carries once the brief is known; the Agents page shows them all.

A role whose work is folded into another role's model call (``roster.covered_by``) lends that
call its guidance too: the Head Writer's prompt carries the Dialogue Writer's, for example.
"""

from __future__ import annotations

from typing import Final

from .playbooks import core_lines
from .roster import covered_by

TYPE_LABELS: Final[dict[str, str]] = {
    "narrative": "a story",
    "explainer": "an explainer",
    "faceless_channel": "a faceless channel video",
    "ad": "an ad",
    "music_video": "a music video",
    "other": "a piece with no standard form",
}
STYLE_LABELS: Final[dict[str, str]] = {
    "photoreal": "lifelike",
    "stylized": "stylized",
    "animation": "animated",
}

# "other" has no conventions to lean on, so every role takes the form from the brief.
OTHER_GUIDANCE: Final[str] = (
    "The brief matches no standard form: take the structure, pace and tone from its logline and "
    "synopsis, and do not force it into an ad, a story or a lesson."
)


def _types(
    narrative: str, explainer: str, faceless_channel: str, ad: str, music_video: str
) -> dict[str, str]:
    return {
        "narrative": narrative,
        "explainer": explainer,
        "faceless_channel": faceless_channel,
        "ad": ad,
        "music_video": music_video,
        "other": OTHER_GUIDANCE,
    }


def _styles(photoreal: str, stylized: str, animation: str) -> dict[str, str]:
    return {"photoreal": photoreal, "stylized": stylized, "animation": animation}


TYPE_GUIDANCE: Final[dict[str, dict[str, str]]] = {
    "PRODUCER": _types(
        "Pin down the main character, what they want, what stands in the way and how it ends.",
        "Pin down the one thing the viewer should understand afterwards, and what they know now.",
        "Pin down the channel's subject, its narrator's attitude and what would repeat in the "
        "next video.",
        "Pin down the offer, the one benefit that matters and what the viewer should do next; "
        "use a fictional or unbranded product unless the person owns the brand, and flag it for "
        "Legal.",
        "Pin down the mood, the visual idea and how the energy rises and falls; the music is an "
        "original instrumental, so do not plan around lyrics or an existing song.",
    ),
    "DIRECTOR": _types(
        "Build on a character's want and the choice it forces; the ending should change how the "
        "beginning looks.",
        "Build on one question: raise it, answer it in steps that each depend on the last, then "
        "show the answer at work.",
        "Let the narrator lead and give every idea its own picture; change the visual idea often "
        "enough that nobody looks away.",
        "Build on one tension the product resolves; make the viewer feel the problem before the "
        "answer, and end on a clear final image.",
        "Build on energy instead of plot: an image that grows, breaks and returns, with cuts and "
        "movement that follow the music's shape.",
    ),
    "HEAD_WRITER": _types(
        "Give the lead a want in the first scene, make things harder in each one after it, and "
        "settle it through something the lead does.",
        "Write one idea per shot group in the order a newcomer needs them, with a concrete "
        "example before any general rule.",
        "Write the narration as the spine, then a specific picture for every line; add a turn or "
        "a new question about every fifteen seconds.",
        "Use problem, turn, proof and call to action; name one benefit and show it instead of "
        "claiming it.",
        "Write a sequence of strong images in sections, such as intro, build, peak and release, "
        "with little or no speech.",
    ),
    "SCRIPT_EDITOR": _types(
        "Check that the lead drives events and that the ending answers the opening.",
        "Check that a newcomer could follow every step, that no term is used before it is "
        "explained and that the takeaway is stated once, clearly.",
        "Check that the narration holds up with the eyes closed and that no two neighboring "
        "lines share the same picture.",
        "Check that the point is clear by halfway, that no claim lacks support and that the call "
        "to action is a single step.",
        "Do not ask for plot; check that the images develop, that the peak is the strongest one "
        "and that shot lengths follow the energy.",
    ),
    "SCREENWRITER": _types(
        "Put the conflict in what people do in the room, not in what they say about it.",
        "Turn each idea into something visible: a model, a comparison or a process seen step by "
        "step.",
        "Write shots with no recurring presenter; use hands, objects, places and details that "
        "illustrate the line.",
        "Show the product or its result in use, in a situation the viewer knows.",
        "Write action with rhythm in it: repeated movement, travel, contrast between sections.",
    ),
    "DIALOGUE": _types(
        "Let characters talk around what they want; save the plain statement for the moment it "
        "costs them something.",
        "Talk to one curious person: you and we, everyday comparisons, one new term at a time.",
        "Give the narrator a steady point of view and the ear of a storyteller; vary sentence "
        "length to keep it alive.",
        "Keep the words few; one line worth remembering beats three that explain.",
        "Leave speech out unless the brief asks for it, and never write lyrics.",
    ),
    "HOOK_WRITER": _types(
        "Open on a character already in trouble or doing something we do not yet understand.",
        "Open on the surprising result or the common mistake, then promise the reason.",
        "Open with the narrator's strongest claim or question over the most striking picture.",
        "Open on the moment the problem hurts or the result delights, never on the product name.",
        "Open on the image people will remember, already in motion.",
    ),
    "RESEARCHER": _types(
        "If it draws on a period, place or profession, check the details an informed viewer would "
        "catch.",
        "Find the core mechanism, the best everyday comparison and where that comparison breaks "
        "down.",
        "Find surprising facts that are well supported, and be extra careful with popular "
        "stories that are often repeated and wrong.",
        "Check every claim about performance, price, health or comparison, and advise leaving "
        "out any that cannot be supported.",
        "Check only the facts the brief itself brings in, such as a place, a period or a craft.",
    ),
    "PRODUCTION_DESIGNER": _types(
        "Let the world reflect the lead's situation, and plan one visible change of light or "
        "color for when it turns.",
        "Keep backgrounds simple and give the thing being explained the accent color every time "
        "it appears.",
        "Choose a look distinctive enough to recognize without a presenter, and easy to repeat "
        "in the next video.",
        "Keep the frame clean around the product, with one accent color that belongs to it.",
        "Push color, light and texture further than usual, and give each section its own "
        "variation of one palette.",
    ),
    "ART_REVIEWER": _types(
        "Hold characters to the highest standard, since the viewer will follow their faces.",
        "Put clarity first: the object being explained must be correct in shape and parts.",
        "Check that places and objects are specific, not generic stock-style imagery.",
        "Check that the product or its stand-in is clean and well formed and carries no real "
        "brand.",
        "Allow bold and abstract choices when they fit the look, and judge impact and consistency.",
    ),
    "CHARACTER_DESIGNER": _types(
        "Give each lead a design that shows who they are before they act.",
        "Keep any guide or example character simple, friendly and quick to read.",
        "Most of these videos show no recurring person; design one only if the brief names one.",
        "Design people the intended viewer would recognize as someone like them.",
        "Design for silhouette and movement, with a costume that catches the light.",
    ),
    "ENVIRONMENT_DESIGNER": _types(
        "Make places that show how their people live.",
        "Make uncluttered settings that keep attention on the subject.",
        "Make varied, atmospheric places that can carry a line of narration alone.",
        "Make one believable setting where the product naturally belongs.",
        "Make places with strong shape and light that can change between sections.",
    ),
    "STORYBOARD": _types(
        "Frame for the character's point of view at the turning points.",
        "Frame so the part being explained is large, central and unobstructed.",
        "Give each narrated line its own distinct image.",
        "Give the product and the last frame the simplest, strongest compositions.",
        "Plan contrasts of size and direction that will cut well to a beat.",
    ),
    "DP": _types(
        "Keep the character's intent and emotion when a shot has to be reworded.",
        "Keep the object, process or comparison accurate when a shot has to be reworded.",
        "Keep the picture matched to its narration line when a shot has to be reworded.",
        "Keep the benefit visible when a shot has to be reworded.",
        "Keep the movement and energy when a shot has to be reworded.",
    ),
    "CONTINUITY": _types(
        "Be strict about faces, clothes and props across a scene.",
        "Be strict that the explained object keeps the same shape, color and parts.",
        "Shots may jump between places freely; check only what recurs, and the overall look.",
        "Be strict about the product's shape, color and size in every shot.",
        "Changes of place, costume and light between shots are part of the form; check that the "
        "performer and the look carry through.",
    ),
    "SHOT_PHOTOREAL": _types(
        "Favor natural performances and light that comes from the scene.",
        "Favor clean, steady views where every part can be seen.",
        "Favor rich detail shots and slow, confident movement.",
        "Favor crisp product detail and flattering, believable light.",
        "Favor dramatic light and strong physical movement.",
    ),
    "SHOT_STYLIZED": _types(
        "Let the style deepen the mood of the scene, not decorate it.",
        "Use the style to simplify and to separate the subject from its background.",
        "Use the style as the channel's signature, the same in every video.",
        "Use the style to make the product memorable, without distorting it.",
        "Take the style as far as the brief allows.",
    ),
    "SHOT_ANIMATION": _types(
        "Act through pose and timing, and let characters think before they move.",
        "Animate the process itself, one change at a time.",
        "Keep the movement simple and loopable behind the narration.",
        "Use snappy timing and one satisfying product moment.",
        "Animate to a pulse, with movement that repeats and builds.",
    ),
    "PERFORMANCE": _types(
        "Play the thought behind the line and keep the voice low and real.",
        "On-screen speech is rare here; when it happens, make it warm and clear.",
        "The narrator carries the words, so keep mouths closed on screen.",
        "Deliver the line like a real recommendation, not a pitch.",
        "Perform with the body and face; no lip-synced singing.",
    ),
    "VFX": _types(
        "Use effects at story turns and keep faces readable through them.",
        "Use effects to reveal what cannot be seen, such as cutaways, scale or flow.",
        "Use one striking effect to hold attention, not many.",
        "Use an effect to dramatize the benefit, never to exaggerate what a product can do.",
        "Let effects rise with the music and peak once.",
    ),
    "POST_SUPERVISOR": _types(
        "Protect the quiet moments when the runtime is tight.",
        "Lock the narration first, because the picture follows it.",
        "Lock the narration first, because it carries the whole piece.",
        "Protect the opening and the last frame above everything else.",
        "Protect the length and shape of the music, because the cut follows it.",
    ),
    "MIX_REVIEWER": _types(
        "Dialogue comes first; check that scenes have room tone and that quiet moments stay quiet.",
        "The narration must be effortless to follow, with music low and steady beneath it.",
        "The voice is the product: check its evenness from line to line and that the pictures "
        "change often enough.",
        "Check that the message survives with the sound off, and that the final line and frame "
        "have time to land.",
        "Music leads: check that it stays full, that effects do not fight it and that cuts feel "
        "tied to its pulse.",
    ),
    "VOICE": _types(
        "Use a narrator only where the script calls for one, with the feeling of someone who "
        "was there.",
        "Sound like a good teacher: warm, unhurried and sure.",
        "Sound like a storyteller the viewer would come back to.",
        "Sound like a trusted friend, with energy but no hard sell.",
        "Keep any spoken line sparse and close.",
    ),
    "COMPOSER": _types(
        "Follow the story's turn, and hold back until it comes.",
        "Keep it light, steady and simple so the ideas stay in front.",
        "Set a mood that lasts under constant speech without tiring the ear.",
        "Make the first seconds count and finish decisively on the last frame.",
        "Lead: clear sections, a strong pulse and a peak worth cutting to.",
    ),
    "SOUND_EFFECTS": _types(
        "Use ambience to place each scene and small sounds to bring us close.",
        "Use a few clear sounds to mark each step.",
        "Use texture under the voice and a light accent on changes of picture.",
        "Make the product's own sound crisp and satisfying.",
        "Stay sparse, so the music has the room.",
    ),
    "EDITOR": _types(
        "Hold on the reaction as long as it is saying something.",
        "Stay on a picture until it has been understood, then move.",
        "Change the picture with each new thought in the narration.",
        "Be quick to the point, and give the last frame time to be read.",
        "Cut with the pulse, then break the pattern once for effect.",
    ),
    "COLORIST": _types(
        "Keep each scene even, and keep the change of color at the turn.",
        "Keep the explained object's color exactly the same throughout.",
        "Keep one recognizable tone across unrelated shots.",
        "Keep the product's color true in every shot.",
        "Match within a section and keep the contrast between sections.",
    ),
    "TITLES": _types(
        "Caption the dialogue without giving away a line before it is said.",
        "Break captions at the end of an idea and spell technical terms correctly.",
        "Caption every narrated word, since many people will watch in silence.",
        "Keep the words of the offer and the call to action exact.",
        "Caption only what is spoken; an instrumental piece may need none.",
    ),
    "LINE_PRODUCER": _types(
        "Expect more retakes on shots with faces and dialogue.",
        "Expect narration on almost every shot, and price the voice for the full runtime.",
        "Expect many short, different shots, and narration throughout.",
        "Expect extra takes on the product and the opening.",
        "Expect a high shot count for the runtime.",
    ),
    "LEGAL": _types(
        "Watch for characters, worlds and plots that closely follow an existing film, show, game "
        "or book.",
        "Real people, companies and works may come up as facts in what is said; say so in the "
        "reason, and flag them all the same so a person can decide.",
        "Watch for true-story subjects about real people, and for well-known internet "
        "characters and jokes.",
        "Watch for real brand names, slogans, packaging and unnamed but obvious competitors.",
        "Watch for quoted lyrics, song titles, performers' looks and famous choreography or "
        "video concepts.",
    ),
    "SAFETY": _types(
        "Conflict and danger are fine when they serve the story and are not graphic.",
        "Be alert to a demonstration that could hurt someone who copies it.",
        "Be alert to shocking imagery used only to hold attention.",
        "Be alert to misleading depictions of what a product does, and to unsafe use of it.",
        "Be alert to flashing images, sexualized performance and glamorized drug use.",
    ),
    "ARCHIVIST": _types(
        "Record each character's look, voice and relationships.",
        "Record the diagrams, colors and terms, so the next one matches.",
        "Record the channel's look and narrator voice, so every video matches.",
        "Record the product's exact look and the approved wording.",
        "Record the palette and motif of each section.",
    ),
    "VERSION_KEEPER": _types(
        "Keep the alternate takes of key performances.",
        "Keep the version whose facts were checked tied to its script.",
        "Keep the reusable shots easy to find for the next video.",
        "Keep each approved version apart, since ads are often revised.",
        "Keep the score and the cut that was made to it together.",
    ),
    "RENDER_WRANGLER": _types(
        "Check that dialogue shots kept their own sound.",
        "Check that every narration line landed on its shot.",
        "Check that every narration line landed on its shot.",
        "Check that the last frame is complete and not cut short.",
        "Check that the music runs unbroken to the end.",
    ),
    "TECHNICAL_QC": _types(
        "Look for dropped sound at dialogue cuts.",
        "Look for a narration track that is present and at the right level throughout.",
        "Look for a narration track that is present and at the right level throughout.",
        "Hold the duration tightly, since ad slots have fixed lengths.",
        "Look closely at the peak level, since music pushes it.",
    ),
    "CREATIVE_QC": _types(
        "Weigh the character's face, expression and action most; the shot must play its story "
        "beat.",
        "Weigh clarity and correctness most; a handsome picture that misleads fails on "
        "brief_match.",
        "Weigh whether the picture illustrates its line and is interesting by itself.",
        "Weigh the product and the benefit most; both must be clear at a glance.",
        "Weigh impact and mood most; unusual framing, light and color are welcome when they fit "
        "the look.",
    ),
    "PACKAGER": _types(
        "Put a character's face and a question in the thumbnail.",
        "Put the subject itself in the thumbnail, large and simple.",
        "Put the most intriguing image in the thumbnail, in the channel's look.",
        "Put the product or its result first.",
        "Put the strongest image and color first.",
    ),
    "AUDIENCE": _types(
        "Say who the viewer will care about, and how soon.",
        "Say what the viewer already believes and where they are likely to get lost.",
        "Say what would make a viewer watch the next video from this channel.",
        "Say what the viewer doubts, and what would settle it in a few seconds.",
        "Say which moment people would replay or share.",
    ),
}

# The roles whose work is on the picture.
STYLE_GUIDANCE: Final[dict[str, dict[str, str]]] = {
    "DIRECTOR": _styles(
        "Keep the staging believable: ordinary physics, real distances and restrained performances.",
        "Use heightened color, light and composition to say what a realistic frame could not.",
        "Use what only animation can do: exaggeration, transformation and impossible views.",
    ),
    "HEAD_WRITER": _styles(
        "Write actions a real person could do in front of a camera, and avoid stunts and "
        "fine hand work.",
        "Write images with a clear graphic idea, and let the setting carry some of the feeling.",
        "Write clear poses, big readable actions and visual jokes or metaphors.",
    ),
    "PRODUCTION_DESIGNER": _styles(
        "Specify real materials, wear and practical light sources, and a lens range.",
        "Specify the rules of the style: contrast, color limits, how shadows and edges behave.",
        "Specify the technique, 2D or 3D, then line weight, shading, shape language and "
        "proportions.",
    ),
    "ART_REVIEWER": _styles(
        "Look for natural skin, true anatomy and light from one direction; a waxy or too-perfect "
        "face is a fault.",
        "Judge anatomy and light by the style's own rules, not by realism.",
        "Judge proportions and line by the character's design; look for mixed techniques and "
        "uneven line or shading.",
    ),
    "CHARACTER_DESIGNER": _styles(
        "Give faces natural asymmetry and texture.",
        "Simplify to a few bold features and keep them exact.",
        "Build from simple shapes with fixed proportions and flat, named colors.",
    ),
    "ENVIRONMENT_DESIGNER": _styles(
        "Add the small signs of use that make a place believable.",
        "Shape light and architecture to the mood.",
        "Simplify backgrounds so characters stand out.",
    ),
    "STORYBOARD": _styles(
        "Frame as a camera in the room would.",
        "Frame for graphic impact.",
        "Frame for silhouette and pose.",
    ),
    "DP": _styles(
        "Describe light and camera as they would be on a real set.",
        "Keep the style words exactly as they were, since they hold the look together.",
        "Keep the animation technique named, and describe poses and timing instead of lenses.",
    ),
    "CONTINUITY": _styles(
        "Compare bone structure, hairline and skin tone as well as costume.",
        "Allow stylized light to shift color, but not design.",
        "Compare proportions, line and flat colors with the character sheet.",
    ),
    "VFX": _styles(
        "Match effects to real physics and the scene's light.",
        "Match effects to the style's shapes and palette.",
        "Draw effects in the same technique as the characters.",
    ),
    "COLORIST": _styles(
        "Protect natural skin tones.",
        "Protect the designed contrast.",
        "Protect flat, exact colors.",
    ),
    "CREATIVE_QC": _styles(
        "Hold hands, faces, contact with objects and gravity to real life.",
        "Do not mark down departures from realism that belong to the style; mark down departures "
        "from the style.",
        "Do not expect realism; look for off-model characters, flickering line and shading that "
        "changes technique.",
    ),
    "PACKAGER": _styles(
        "Use a sharp, natural frame with one clear face or object.",
        "Use the frame that shows the style at its best.",
        "Use a strong pose against a simple background.",
    ),
}


def _key(value: object) -> str:
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


def guidance(role: str, content_type: object = "", visual_style: object = "") -> list[str]:
    """The lines a role's prompt carries for this kind of production; empty when unknown.

    Includes the guidance of the roles this one covers, and the role's sections of the project
    type's core playbook (``playbooks.py``).
    """
    kind, style = _key(content_type), _key(visual_style)
    roles = (role, *covered_by(role))
    lines = [t for r in roles if (t := TYPE_GUIDANCE.get(r, {}).get(kind))]
    lines += [t for r in roles if (t := STYLE_GUIDANCE.get(r, {}).get(style))]
    if not lines:
        return []
    labels = [
        label for label in (TYPE_LABELS.get(kind), STYLE_LABELS.get(style)) if label is not None
    ]
    return [
        f"For this kind of production ({', '.join(labels)}):",
        *(f"- {line}" for line in dict.fromkeys(lines)),
        *core_lines(role, kind),
    ]


def role_guidance(role: str) -> list[dict[str, str]]:
    """Everything one role changes by project type and look, for the Agents page."""
    return [
        {"kind": kind, "key": key, "text": text}
        for kind, table in (("type", TYPE_GUIDANCE), ("style", STYLE_GUIDANCE))
        for key, text in table.get(role, {}).items()
    ]
