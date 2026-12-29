"""Looks: small JSON files, checked strictly before any frame is touched."""
import difflib
import json
import math
import os

LOOKS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "looks")
MAX_LOOK_BYTES = 64 * 1024


class LookError(ValueError):
    """The look file has a problem. The message lists every one of them."""


def num(default, low, high):
    return {"kind": "number", "default": default, "low": low, "high": high}


def auto(low, high):
    return {"kind": "auto", "default": "auto", "low": low, "high": high}


def colour(default):
    return {"kind": "colour", "default": default}


# Every default below is "no change", so a look only lists what it wants.
SCHEMA = {
    "haze": {
        "strength": num(0, 0, 1),            # 0 is off, 1 is the full physical amount
        "visibility": auto(0.1, 1e6),        # distance where contrast falls to 2 percent
        "reach": num(1.0, 0.05, 20),         # for "auto": visibility in multiples of the scene's depth
        "start": num(0, 0, 1e6),             # clear air close to the camera
        "limit": num(0.96, 0, 1),            # the haziest any object may get
        "colour": {"kind": "colour-auto", "default": "auto"},
        "colour_fallback": colour([0.62, 0.68, 0.76]),
        "wavelength": num(0, 0, 2),          # red light carries further than blue
    },
    "height": {
        "amount": num(0, 0, 1),              # 0: even air, 1: haze that thins fully with height
        "falloff": auto(0.01, 1e6),          # height over which the haze thins to 37 percent
        "base": {"kind": "auto", "default": "auto", "low": -1e6, "high": 1e6},
    },
    "light": {
        "amount": num(0, 0, 1),              # how far the haze colour shifts toward the light
        "colour": colour([1.0, 0.82, 0.6]),
        "direction": {"kind": "direction", "default": "auto"},
        "spread": num(0.7, 0, 0.98),         # near 0 is wide and even, near 1 is tight round the light
    },
    "sky": {
        "amount": num(0.6, 0, 1),            # haze over the sky at the horizon
        "horizon": num(12, 0.5, 90),         # degrees above the horizon where it has mostly gone
    },
    "edges": {
        "radius": num(2, 0, 6),              # pixels searched for the two sides of an outline
        "blur": num(1, 0, 3),                # trust in the camera's focus data for blurred near things
    },
    "glow": {
        "amount": num(0, 0, 2),
        "threshold": num(0.75, 0, 8),
        "size": num(0.03, 0.002, 0.25),      # as a part of the picture height
        "tint": colour([1.0, 0.94, 0.86]),
    },
    "lens": {
        "softness": num(0, 0, 1),
        "split": num(0, 0, 4),               # pixels of colour split in the corners at 1080 lines
        "vignette": num(0, 0, 1),
    },
    "tone": {
        "exposure": num(0, -4, 4),
        "contrast": num(0, -0.5, 0.5),
        "saturation": num(1, 0, 2),
        "lift": num(0, 0, 0.1),
        "roll_off": num(0, 0, 1),            # how early highlights start to ease toward white
    },
    "grain": {
        "amount": num(0, 0, 0.2),
        "size": num(1.3, 0.5, 6),
        "colour": num(0.15, 0, 1),
        "seed": {"kind": "whole", "default": 1, "low": 0, "high": 2 ** 31 - 1},
    },
    "clean": {
        "deband": num(0, 0, 1),              # smooths 8-bit steps in flat areas of the source
    },
}
TOP_LEVEL = ("name", "about", "base")


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _hint(word, options):
    near = difflib.get_close_matches(str(word), list(options), 1)
    return f" (did you mean {near[0]!r}?)" if near else f" (known: {', '.join(options)})"


def _check_colour(v):
    if isinstance(v, str) and len(v) == 7 and v[0] == "#":
        try:
            parts = [int(v[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        except ValueError:
            return None
        return parts
    if isinstance(v, list) and len(v) == 3 and all(_is_number(x) and 0 <= x <= 1 for x in v):
        return [float(x) for x in v]
    return None


def _check(where, rule, v):
    """Return (value, problem)."""
    kind = rule["kind"]
    if kind == "auto" and v == "auto":
        return v, None
    if kind in ("number", "auto", "whole"):
        extra = ' or "auto"' if kind == "auto" else ""
        if not _is_number(v):
            return None, f"{where} should be a number{extra}, not {json.dumps(v)[:60]}"
        if kind == "whole" and v != int(v):
            return None, f"{where} should be a whole number"
        if not rule["low"] <= v <= rule["high"]:
            return None, f"{where} is {v:g}, it should be from {rule['low']:g} to {rule['high']:g}{extra}"
        return (int(v) if kind == "whole" else float(v)), None
    if kind == "colour-auto" and v == "auto":
        return v, None
    if kind in ("colour", "colour-auto"):
        c = _check_colour(v)
        if c is None:
            return None, f'{where} should be "#rrggbb" or three numbers from 0 to 1'
        return c, None
    if v == "auto":                                           # direction
        return v, None
    if isinstance(v, list) and len(v) == 3 and all(_is_number(x) for x in v) and math.hypot(*v) > 1e-6:
        size = math.hypot(*v)
        return [x / size for x in v], None
    return None, f'{where} should be "auto" or a direction [x, y, z] pointing from the scene to the light'


def named_looks():
    return sorted(f[:-5] for f in os.listdir(LOOKS_DIR) if f.endswith(".json"))


def _read(path):
    if os.path.getsize(path) > MAX_LOOK_BYTES:
        raise LookError(f"{path} is over {MAX_LOOK_BYTES // 1024} KB, that is not a look file")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as e:
        raise LookError(f"{path} is not valid JSON: {e}") from None


def resolve(data):
    """Check a look and fill in every default. Raises LookError naming every problem at once."""
    if not isinstance(data, dict):
        raise LookError("a look should be a JSON object")
    problems = []
    out = {s: {k: r["default"] for k, r in fields.items()} for s, fields in SCHEMA.items()}
    if "base" in data:
        if data["base"] in named_looks():
            parent = _read(os.path.join(LOOKS_DIR, data["base"] + ".json"))
            parent.pop("base", None)                          # built-in looks stand alone
            out = resolve(parent)
        else:
            problems.append(f"base {data['base']!r} is not a named look" + _hint(data["base"], named_looks()))
    for section, fields in data.items():
        if section in TOP_LEVEL:
            continue
        if section not in SCHEMA:
            problems.append(f"unknown section {section!r}" + _hint(section, SCHEMA))
            continue
        if not isinstance(fields, dict):
            problems.append(f"{section} should be an object")
            continue
        for key, v in fields.items():
            rule = SCHEMA[section].get(key)
            if rule is None:
                problems.append(f"unknown setting {section}.{key}" + _hint(key, SCHEMA[section]))
                continue
            value, problem = _check(f"{section}.{key}", rule, v)
            if problem:
                problems.append(problem)
            else:
                out = {**out, section: {**out[section], key: value}}
    if problems:
        raise LookError("the look has problems:\n  - " + "\n  - ".join(problems))
    return out


def load(name_or_path):
    """A named look, or a path to a JSON file."""
    if name_or_path in named_looks():
        return resolve(_read(os.path.join(LOOKS_DIR, name_or_path + ".json")))
    if os.path.isfile(name_or_path):
        return resolve(_read(name_or_path))
    raise LookError(f"no look called {name_or_path!r}" + _hint(name_or_path, named_looks()))


def with_changes(look, changes):
    """Apply command line changes such as haze.strength=0.5 to a resolved look."""
    extra = {}
    for text in changes or []:
        path, eq, raw = text.partition("=")
        section, dot, key = path.strip().partition(".")
        if not eq or not dot:
            raise LookError(f"--set needs section.setting=value, not {text!r}")
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw.strip()
        extra.setdefault(section, {})[key] = value
    merged = {s: {**look[s], **extra.pop(s, {})} for s in look}
    return resolve({**merged, **extra})


def is_nothing(look):
    """True when the look changes no pixel, so frames can be passed through exactly."""
    t = look["tone"]
    return (look["haze"]["strength"] == 0 and look["glow"]["amount"] == 0 and look["grain"]["amount"] == 0
            and look["clean"]["deband"] == 0
            and all(look["lens"][k] == 0 for k in ("softness", "split", "vignette"))
            and t["exposure"] == t["contrast"] == t["lift"] == t["roll_off"] == 0 and t["saturation"] == 1)
