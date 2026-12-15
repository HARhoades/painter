"""Hot spot: students click on an image; one region is right. Canvas slug: hot-spot.

The image is either already in Canvas (image_url, from a pulled quiz or a
past push) or a file in the draft's media folder (image_file, relative to the
draft), which a push uploads through the items API's media upload URL.

The region is in proportions of the image (0 to 1), as Canvas stores it:
- square: [top-left, bottom-right]
- oval: [centre, {x: width, y: height}]
- polygon: the corners, in order (3 or more)
"""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded

SLUG = "hot-spot"
LABEL = "Hot spot"
DESCRIPTION = "Students click the right place on an image."
SHAPES = ("square", "oval", "polygon")

FIELDS = (
    Field("region", "hotspot", "Image and the right region",
          "Choose an image, pick a shape, then click on the image to draw the region.",
          required=True),
)


def default_body() -> dict:
    return {"image_url": None, "image_file": None, "shape": "square", "points": []}


def _in_unit(p) -> bool:
    return isinstance(p, dict) and all(isinstance(p.get(k), (int, float))
                                       and not isinstance(p.get(k), bool)
                                       and 0 <= p[k] <= 1 for k in ("x", "y"))


def check(body: dict, points, problems) -> None:
    if not body.get("image_url") and not body.get("image_file"):
        problems("region", "choose an image")
    elif body.get("image_file") and not body.get("image_url"):
        problems("region", "the image is uploaded to Canvas when the quiz is pushed",
                 blocking=False)
    shape, pts = body.get("shape"), body.get("points") or []
    if shape not in SHAPES:
        problems("region", "the region is a square, an oval or a polygon")
    elif shape in ("square", "oval") and len(pts) != 2:
        problems("region", f"draw the {shape}: it needs 2 clicks")
    elif shape == "polygon" and len(pts) < 3:
        problems("region", "draw the polygon: it needs 3 corners or more")
    if any(not _in_unit(p) for p in pts):
        problems("region", "the region goes outside the image")
    if shape == "square" and len(pts) == 2 and _in_unit(pts[0]) and _in_unit(pts[1]) and \
            (pts[0]["x"] >= pts[1]["x"] or pts[0]["y"] >= pts[1]["y"]):
        problems("region", "the square has no area; draw it again")


def encode(body: dict) -> Encoded:
    return Encoded(
        interaction_data={"image_url": body.get("image_url") or ""},
        properties={},
        scoring_data={"value": {"type": body.get("shape") or "square",
                                "coordinates": [{"x": p["x"], "y": p["y"]}
                                                for p in body.get("points") or []]}},
        scoring_algorithm="HotSpot")


def editable_entry(entry: dict) -> bool:
    value = (entry.get("scoring_data") or {}).get("value")
    return isinstance(value, dict) and value.get("type") in SHAPES


def decode(entry: dict) -> dict:
    value = (entry.get("scoring_data") or {}).get("value") or {}
    return {"image_url": (entry.get("interaction_data") or {}).get("image_url") or None,
            "image_file": None, "shape": value.get("type") or "square",
            "points": [{"x": p.get("x"), "y": p.get("y")}
                       for p in value.get("coordinates") or [] if isinstance(p, dict)]}
