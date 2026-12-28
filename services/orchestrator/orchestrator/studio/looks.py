"""Ready-made looks, lenses and camera moves a person picks by picture. Pure.

A look goes ahead of the Production Designer's words on every picture and shot. A lens or a
move becomes the camera line of one shot. The colors are only for the tile that shows a look.
"""

from __future__ import annotations

from typing import Final, TypedDict


class Look(TypedDict):
    id: str
    label: str
    words: str
    colors: list[str]


class CameraChoice(TypedDict):
    id: str
    label: str
    group: str  # "lens" or "move"
    words: str


LOOKS: Final[tuple[Look, ...]] = (
    {
        "id": "golden-hour",
        "label": "Golden hour",
        "words": "low warm sun, long soft shadows, amber and rose palette, gentle haze",
        "colors": ["#3b2a3f", "#a8553a", "#e8954a", "#f6c979", "#fdeecb"],
    },
    {
        "id": "neon-night",
        "label": "Neon night",
        "words": "night, wet streets, magenta and cyan neon light, deep blacks, glowing signs "
        "without readable text",
        "colors": ["#0b0b1f", "#3a1160", "#d6248f", "#1fc3d8", "#e9f7ff"],
    },
    {
        "id": "black-and-white",
        "label": "Black and white",
        "words": "black and white, hard side light, strong contrast, fine film grain",
        "colors": ["#0c0c0c", "#3a3a3a", "#7c7c7c", "#bdbdbd", "#f4f4f4"],
    },
    {
        "id": "soft-pastel",
        "label": "Soft pastel",
        "words": "even soft daylight, pastel pink, mint and cream, clean simple shapes",
        "colors": ["#f7c6d0", "#fbe3d6", "#fff6e5", "#cfeee0", "#bcd9f2"],
    },
    {
        "id": "cold-winter",
        "label": "Cold winter",
        "words": "overcast cold light, slate blue and white palette, low saturation, crisp air",
        "colors": ["#1f2d3a", "#48617a", "#8aa5bb", "#c9d8e3", "#f3f7fa"],
    },
    {
        "id": "warm-seventies",
        "label": "Warm seventies",
        "words": "warm faded film stock, mustard, brown and olive palette, soft lens glow, grain",
        "colors": ["#3d2a1c", "#8a5a2b", "#c98d2b", "#9a9a4a", "#efdfb8"],
    },
    {
        "id": "bright-cartoon",
        "label": "Bright cartoon",
        "words": "flat saturated colors, bold outlines, simple shading, cheerful daylight",
        "colors": ["#1c3faa", "#17a2e0", "#ffd23f", "#ff6b35", "#ffffff"],
    },
    {
        "id": "paper-craft",
        "label": "Paper craft",
        "words": "everything made of cut paper, visible fibers and layers, soft table-top light",
        "colors": ["#5c4a3d", "#c96f4a", "#e9c46a", "#7fb7a3", "#f7f0e3"],
    },
    {
        "id": "clay",
        "label": "Clay",
        "words": "hand-made clay models with fingerprints, rounded shapes, warm studio light, "
        "shallow depth of field",
        "colors": ["#4a3b52", "#b5594f", "#e39b63", "#8fb08c", "#f3e2cf"],
    },
    {
        "id": "watercolor",
        "label": "Watercolor",
        "words": "loose watercolor washes on rough paper, bleeding edges, pale airy light",
        "colors": ["#35506b", "#7ba7bc", "#c3d9cf", "#f0cfa8", "#fbf7ee"],
    },
)

CAMERA: Final[tuple[CameraChoice, ...]] = (
    {"id": "wide", "label": "Wide", "group": "lens", "words": "Wide shot, 24 mm lens"},
    {"id": "normal", "label": "Natural", "group": "lens", "words": "Medium shot, 35 mm lens"},
    {
        "id": "portrait",
        "label": "Portrait",
        "group": "lens",
        "words": "Close-up, 85 mm lens, blurred background",
    },
    {
        "id": "macro",
        "label": "Macro",
        "group": "lens",
        "words": "Macro lens, extreme close-up, very shallow focus",
    },
    {"id": "still", "label": "Still", "group": "move", "words": "locked-off camera, no movement"},
    {"id": "push-in", "label": "Push in", "group": "move", "words": "slow push in"},
    {"id": "pull-out", "label": "Pull out", "group": "move", "words": "slow pull out"},
    {"id": "pan", "label": "Pan", "group": "move", "words": "slow pan from left to right"},
    {"id": "tilt-up", "label": "Tilt up", "group": "move", "words": "slow tilt up"},
    {
        "id": "tracking",
        "label": "Follow",
        "group": "move",
        "words": "smooth tracking shot beside the subject",
    },
    {"id": "orbit", "label": "Circle", "group": "move", "words": "slow circle around the subject"},
    {"id": "crane-up", "label": "Rise", "group": "move", "words": "crane up over the scene"},
    {
        "id": "handheld",
        "label": "Handheld",
        "group": "move",
        "words": "handheld camera, slight natural shake",
    },
)


def look_by_id(look_id: str) -> Look | None:
    return next((look for look in LOOKS if look["id"] == look_id), None)
