"""Perception for the SIMULATED path: text frame description -> structured detections.

A real deployment gets detections from a VLM (see `video.py`). For simulated frames we parse
the free-text description deterministically, so tests have exact ground truth and the demo
runs with zero API calls. Output is the same `Detection` model the VLM path produces.
"""
from __future__ import annotations

import re

from .schema import Detection

COLORS = ["light blue", "dark blue", "black", "white", "silver", "grey", "gray", "red", "blue", "green", "yellow",
          "orange", "brown", "beige", "maroon", "navy", "dark", "purple", "pink"]
MAKES = {"ford": "Ford", "toyota": "Toyota", "honda": "Honda", "tesla": "Tesla",
         "chevrolet": "Chevrolet", "chevy": "Chevrolet", "bmw": "BMW", "audi": "Audi",
         "mercedes": "Mercedes", "nissan": "Nissan", "hyundai": "Hyundai", "kia": "Kia",
         "mahindra": "Mahindra", "tata": "Tata", "suzuki": "Suzuki", "maruti": "Maruti",
         "volkswagen": "Volkswagen", "jeep": "Jeep", "dodge": "Dodge", "ram": "RAM"}
VEHICLE_WORDS = {"truck": "truck", "pickup": "truck", "lorry": "truck", "car": "car",
                 "sedan": "sedan", "hatchback": "hatchback", "suv": "suv", "van": "van",
                 "motorcycle": "motorcycle", "motorbike": "motorcycle", "scooter": "scooter",
                 "bus": "bus", "vehicle": None}
PERSON_WORDS = ["person", "man", "woman", "individual", "people", "persons", "guard",
                "worker", "intruder", "figure", "pedestrian", "men", "women", "someone"]
ANIMAL_WORDS = {"dog": "dog", "cat": "cat", "deer": "deer", "cow": "cow", "animal": None}
OBJECT_WORDS = {"bag": "bag", "backpack": "bag", "package": "package", "box": "box",
                "parcel": "package", "suitcase": "bag"}
ACTIONS = [  # first match wins, so order specific -> generic
    ("climbing", "climbing"), ("jumping", "climbing"), ("crossing the fence", "climbing"),
    ("cutting", "tampering"), ("tampering", "tampering"), ("prying", "tampering"),
    ("entering", "entering"), ("enters", "entering"), ("arriving", "entering"),
    ("pulling in", "entering"), ("exiting", "exiting"), ("leaving", "exiting"),
    ("leaves", "exiting"), ("driving out", "exiting"),
    ("left behind", "unattended"), ("unattended", "unattended"), ("abandoned", "unattended"),
    ("loitering", "loitering"), ("lingering", "loitering"), ("pacing", "loitering"),
    ("standing", "standing"), ("waiting", "standing"), ("idling", "standing"),
    ("walking", "walking"), ("running", "running"), ("parked", "parked"),
    ("parking", "parking"), ("driving", "driving"), ("unloading", "unloading"),
    ("loading", "loading"), ("delivering", "delivering"),
]
NEGATIVE_PHRASE = re.compile(r"\b(?:no|nobody|nothing|without)\s+(?:people|persons?|vehicles?|cars?|activity|movement|one|else)?[^,;]*")
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "several": 3, "group": 3}


def _find_color(text: str) -> str | None:
    for c in COLORS:
        if re.search(rf"\b{c}\b", text):
            return "grey" if c == "gray" else c
    return None


def _find_action(text: str) -> str | None:
    for kw, act in ACTIONS:
        if kw in text:
            return act
    return None


def _first_pos(clause: str, words) -> int:
    pos = [m.start() for w in words if (m := re.search(rf"\b{w}s?\b", clause))]
    return min(pos) if pos else 10**6


def _subject_kind(clause: str) -> str | None:
    cands = {
        "vehicle": min(_first_pos(clause, VEHICLE_WORDS), _first_pos(clause, MAKES)),
        "person": _first_pos(clause, PERSON_WORDS),
        "animal": _first_pos(clause, ANIMAL_WORDS),
        "object": _first_pos(clause, OBJECT_WORDS),
    }
    kind, pos = min(cands.items(), key=lambda kv: kv[1])
    return kind if pos < 10**6 else None


def _split_clauses(caption: str) -> list[str]:
    # ';' and ' while ' always separate objects; ' and ' separates only when followed by an object phrase
    parts = re.split(r";|\.\s|\bwhile\b|\bmeanwhile\b", caption.lower())
    out: list[str] = []
    for p in parts:
        out.extend(re.split(r",?\s+and\s+(?=(?:a|an|another|two|three|one|the|\d+)\s)", p))
    return [p.strip() for p in out if p and p.strip()]


def parse_caption(caption: str) -> list[Detection]:
    """Extract detections from a free-text frame description.

    >>> [d.label() for d in parse_caption("Blue Ford F150 entering through the main gate")]
    ['Blue Ford F150']
    """
    dets: list[Detection] = []
    for clause in _split_clauses(caption):
        # drop negated phrases ("no people around") but keep the rest of the clause
        clause = NEGATIVE_PHRASE.sub("", clause).strip(" ,")
        if not clause:
            continue
        action = _find_action(clause)
        # the grammatical subject is the FIRST object noun in the clause:
        # "two men loading boxes into the van" is about people, not the van
        subject = _subject_kind(clause)
        # --- vehicles
        make = next((MAKES[m] for m in MAKES if re.search(rf"\b{m}\b", clause)), None)
        vword = next((w for w in VEHICLE_WORDS if re.search(rf"\b{w}s?\b", clause)), None)
        if subject == "vehicle" and (make or vword):
            model = None
            if make:
                m = re.search(rf"\b{make.lower()}\s+([a-z0-9\-]+)", clause)
                if m and m.group(1) not in VEHICLE_WORDS and m.group(1) not in ("at", "near", "in", "is"):
                    model = m.group(1).upper() if re.search(r"\d", m.group(1)) else m.group(1).title()
            subtype = VEHICLE_WORDS.get(vword) if vword else None
            if model and model.upper().startswith("F") and model[1:].isdigit():
                subtype = subtype or "truck"
            dets.append(Detection(obj_type="vehicle", subtype=subtype, color=_find_color(clause),
                                  make=make, model=model, action=action))
            continue
        # --- people
        pword = next((w for w in PERSON_WORDS if re.search(rf"\b{w}\b", clause)), None)
        if pword and subject in ("person", "vehicle"):
            count = 1
            m = re.search(r"\b(a|an|one|two|three|four|five|six|several|group|\d+)\b(?:\s+\w+)?\s+(?:of\s+)?(people|persons|men|women|individuals|person|man|woman)", clause)
            if m:
                tok = m.group(1)
                count = int(tok) if tok.isdigit() else NUMBER_WORDS.get(tok, 1)
            elif pword in ("people", "persons", "men", "women"):
                count = 2
            carrying = None
            cm = re.search(r"carrying (?:a |an )?(\w+)", clause)
            if cm:
                carrying = cm.group(1)
            # clothing colour: look after 'in'/'wearing'
            cc = re.search(r"\b(?:in|wearing)\s+(?:a\s+)?(\w+)\s+(?:\w+\s+)?(?:jacket|hoodie|shirt|coat|clothes|clothing|uniform|vest|top)", clause)
            color = None
            if cc and cc.group(1) in COLORS:
                color = "grey" if cc.group(1) == "gray" else cc.group(1)
            dets.append(Detection(obj_type="person", color=color, action=action,
                                  carrying=carrying, count=count))
            continue
        aword = next((w for w in ANIMAL_WORDS if re.search(rf"\b{w}s?\b", clause)), None)
        if aword:
            dets.append(Detection(obj_type="animal", subtype=ANIMAL_WORDS[aword] or "animal",
                                  color=_find_color(clause), action=action))
            continue
        oword = next((w for w in OBJECT_WORDS if re.search(rf"\b{w}\b", clause)), None)
        if oword:
            dets.append(Detection(obj_type="object", subtype=OBJECT_WORDS[oword],
                                  color=_find_color(clause), action=action))
    return dets
