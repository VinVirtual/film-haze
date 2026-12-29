"""Look files: strict, helpful, and never silently wrong."""
import json

import pytest
from conftest import make_look

from engine import look


@pytest.mark.parametrize("name", look.named_looks())
def test_every_named_look_is_valid_and_says_what_it_is(name):
    assert look.load(name)
    data = json.load(open(f"{look.LOOKS_DIR}/{name}.json", encoding="utf-8"))
    assert data["name"] == name and len(data["about"]) > 10


def test_only_none_does_nothing():
    assert [n for n in look.named_looks() if look.is_nothing(look.load(n))] == ["none"]
    assert look.is_nothing(make_look())


@pytest.mark.parametrize("section, values", [
    ("haze", {"strength": 1.5}), ("haze", {"strength": -0.1}), ("haze", {"strength": "high"}),
    ("haze", {"strength": True}), ("haze", {"strength": None}), ("haze", {"visibility": 0}),
    ("haze", {"visibility": "far"}), ("haze", {"colour": "#12"}), ("haze", {"colour": "#gggggg"}),
    ("haze", {"colour": [0.1, 0.2]}), ("haze", {"colour": [0, 0, 2]}), ("light", {"direction": [0, 0, 0]}),
    ("light", {"direction": "up"}), ("grain", {"seed": 1.5}), ("grain", {"amount": float("nan")}),
    ("glow", {"amount": float("inf")}), ("glow", 3),
])
def test_bad_values_are_refused(section, values):
    with pytest.raises(look.LookError, match=section):
        make_look(**{section: values})


def test_all_problems_are_listed_at_once_with_hints():
    with pytest.raises(look.LookError) as e:
        look.resolve({"haze": {"strenght": 1, "limit": 9}, "glows": {}})
    text = str(e.value)
    assert "'strength'" in text and "haze.limit" in text and "'glow'" in text


def test_base_is_extended_not_replaced(tmp_path):
    p = tmp_path / "mine.json"
    p.write_text('{"base": "morning-mist", "haze": {"strength": 0.3}}')
    mine, parent = look.load(str(p)), look.load("morning-mist")
    assert mine["haze"]["strength"] == 0.3
    assert mine["haze"]["wavelength"] == parent["haze"]["wavelength"] and mine["glow"] == parent["glow"]


@pytest.mark.parametrize("base", ["../secrets", "/etc/passwd", "nope", 5])
def test_base_can_only_be_a_named_look(base):
    with pytest.raises(look.LookError, match="base"):
        look.resolve({"base": base})


@pytest.mark.parametrize("text", ["", "{", "[1]", '"x"', "[" * 5000])
def test_broken_files_give_a_plain_error(tmp_path, text):
    p = tmp_path / "bad.json"
    p.write_text(text)
    with pytest.raises(look.LookError):
        look.load(str(p))


def test_huge_files_and_unknown_names_are_refused(tmp_path):
    p = tmp_path / "big.json"
    p.write_text(" " * 70000 + "{}")
    with pytest.raises(look.LookError, match="64 KB"):
        look.load(str(p))
    with pytest.raises(look.LookError, match="golden-hour"):
        look.load("golden-huor")


def test_changes_from_the_command_line():
    out = look.with_changes(make_look(), ["haze.strength=0.5", "haze.colour=#ff0000", "light.direction=[0,3,4]"])
    assert out["haze"]["strength"] == 0.5 and out["haze"]["colour"] == [1, 0, 0]
    assert out["light"]["direction"] == [0, 0.6, 0.8]
    for bad in ("haze.strength", "strength=1", "haze.strength=2", "nope.x=1"):
        with pytest.raises(look.LookError):
            look.with_changes(make_look(), [bad])
