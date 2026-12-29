# film-haze

[![test](https://github.com/VinVirtual/film-haze/actions/workflows/test.yml/badge.svg)](https://github.com/VinVirtual/film-haze/actions/workflows/test.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

![Before and after, one above the other: a harbour at dawn. Before, the far cranes, the bridge and the hills are as dark and crisp as the quay. After, each layer of distance is paler, the sun warms the air behind the bridge, and the lamps glow a little](examples/harbour/before-after.jpg)

**Real distance haze and a film finish for shots you have already rendered.** No second render: it needs your finished frames and a cheap depth pass.

[Before/after video](examples/harbour/before-after.mp4) (the line swings across the picture)

Many 3D films look fake because far things are as crisp and dark as near things. In real air they are not: light fades with distance and the air adds its own glow. film-haze puts that back, then adds what a lens and film would.

It is packaged as a [Claude Code](https://claude.com/claude-code) skill (`SKILL.md` tells the assistant how to use it), and it works by hand from the command line.

## What it does

- **Haze that follows distance**, with the fall-off of real light in air, and thins with height if you want mist near the ground.
- **A haze colour taken from your own sky**, shifting toward the sun where the camera faces it.
- **Clean edges.** Pixels where near and far mix are split into their two sides, so objects get no outline and wires do not turn into dots. Out-of-focus near things keep clear air as far as their blur reaches.
- **Glow, lens softness, colour split toward the corners, vignette, highlight roll-off, grain.** Each can be turned off.
- **Steady over time.** Automatic values are settled once per shot. Grain is new in every frame, always equally strong, and the same again on every run.
- **Looks** in small JSON files, checked strictly, with seven named ones to start from.
- **Safe with your files.** It never writes to the source folder, carries on after a stop, and keeps to a memory limit.
- **Pictures to judge by**: before/after video, still, enlarged crops, contact sheet.

![The harbour frame in four named looks: clear-day, morning-mist, golden-hour and thick-fog](examples/harbour/looks.jpg)

*The same frame in four looks: 1 clear-day, 2 morning-mist, 3 golden-hour, 4 thick-fog.*

## Limits

- **It treats a picture, it does not simulate light.** No shafts of light, no shadows in the haze, no light bounced by it.
- **One depth per point.** Glass, mirrors and water get the haze of their own surface, not of what you see in them.
- **Motion blur is only partly handled.** The depth pass is sharp. Fast things near the camera may show a rim. `edges.radius` 4 helps.
- **Finished PNG frames have lost their brightest light.** A lamp and a white wall are both 1.0, so both glow. Linear EXR frames glow better, but there is no filmic view transform here: the result is plain sRGB with a highlight roll-off.
- **Where many thin things overlap** (a cable over a truss over a hill) some pixels are a best guess.
- **Perspective cameras only.** No panorama and no orthographic view.
- The depth pass must come from the same camera and animation as the colour frames.
- Tested on Linux with Blender 5.3 only. The pass script has code for Blender 4 names, but that has not been run. macOS and Windows have not been tested, and Windows cannot run the launcher script as it is.

## Install

```bash
git clone https://github.com/VinVirtual/film-haze ~/.claude/skills/film-haze
cd ~/.claude/skills/film-haze
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./check_env.sh
```

If `python3 -m venv` fails (some Linux systems leave it out), use [uv](https://docs.astral.sh/uv/): `uv venv .venv && uv pip install --python .venv -r requirements.txt`.

| Needed | Why |
|---|---|
| Python 3.10 or newer, numpy, Pillow | the maths and the pictures |
| OpenEXR (the official Python package, installed as a ready-made wheel) | reading depth |
| imageio-ffmpeg | brings its own ffmpeg, for MP4 and 16-bit PNG |
| Blender | only for making the depth passes |

No GPU is used.

## Quick start

```bash
H=~/.claude/skills/film-haze
# 1. depth, from the .blend file the frames came from (CPU, no light bounces, the file is not changed)
$H/film-haze passes shot.blend passes/ --sky --scale 4 --samples 1 --frames 1-96
# 2. try a look on one frame
$H/film-haze run frames/ passes/ --look morning-mist --out try/ --frames 40
$H/film-haze compare frames/ try/ --stacked --out try.png
# 3. the whole shot, and a before/after video
$H/film-haze run frames/ passes/ --look morning-mist --out finished/
$H/film-haze compare frames/ finished/ --out before-after.mp4
```

Not using Blender? Any depth pass will do: EXR, `.npy` or 16-bit PNG. Without `camera.json`, give `--fov`, `--camera-height` and `--pitch`.

## Commands

| Command | What it does |
|---|---|
| `film-haze passes <file.blend> <out>` | depth passes and `camera.json`. `--sky`, `--height`, `--scale`, `--samples`, `--threads`, `--frames`, `--clay` |
| `film-haze inspect <frames> <depth>` | the settled values, and how much haze falls at which distance |
| `film-haze run <frames> <depth> --out <folder>` | treats the frames. `--look`, `--set section.setting=value`, `--frames`, `--memory`, `--workers`, `--bits 16`, `--force` |
| `film-haze compare <before> <after> --out <file>` | `.mp4` with a moving line, or a still. `--stacked`, `--at`, `--crop x,y,w,h`, `--zoom`, `--loops` |
| `film-haze sheet <frames> --out <file>` | contact sheet |
| `film-haze video <frames> --out <file.mp4>` | encodes frames. `--fps`, `--quality`, `--ten-bit` |
| `film-haze looks [name]`, `film-haze lint <look.json>` | lists or prints looks, checks a look file |
| `film-haze check`, `film-haze test` | checks the tools, runs the tests |

Exit codes: 0 fine, 1 a problem with a plain message, 2 a mistake in the command.

## Your own look

```json
{
  "base": "morning-mist",
  "haze": { "reach": 1.7, "start": 25 },
  "light": { "amount": 0.7, "colour": "#ffc98f" }
}
```

Every setting, its range and its meaning: [`references/looks.md`](references/looks.md).

## How it works

1. `engine/blender/passes.py` renders depth with Cycles on the CPU, with no bounces, blur or compositor and a fixed seed, larger than the picture so that thin things are caught.
2. Haze is worked out for every depth sample: `exp(-3.912 x distance / visibility)`, summed exactly along the line of sight when the air thins with height.
3. Near every jump in haze, the pixel is split into its two sides from its colour and its depth samples. Each side gets its own haze.
4. Lens, tone and grain steps follow, in linear light where that matters, and the result is rounded with a small random offset so skies do not band.

The full order, the list of traps and the measured memory use: [`references/how-it-works.md`](references/how-it-works.md).

## The example

`examples/harbour/` is a harbour at dawn, built entirely in code: a rail out of focus by the camera, a quay with cranes, a ship, a tug, a drone, a suspension bridge at about 1.2 km and hills beyond.

```bash
examples/harbour/make.sh /tmp/harbour 1-60     # scene, colour, depth, finished frames, pictures
```

It is 60 frames of 960x540 at 16 samples, rendered on three CPU threads that were slowed on purpose to keep the machine cool and were shared with other work. In that state a colour frame took about 51 seconds (median) and a depth pass at four times the size took about 20 to 40. So depth is cheaper than the picture here, but not free: the scene is simple, and most of the cost is the size. Expect a bigger gap in scenes that are slow to light. Treating all 60 frames took 2 minutes 7 seconds, five at a time. The depth files take about 69 MB per frame at that size, so delete them when you are done.

The mean brightness of a patch of still sky moves by at most 0.12 of an 8-bit step from one finished frame to the next.

![Enlarged crops, before on the left and after on the right: a far crane in front of hills, the bridge tower and its cables, a drone and a crane boom against the sky, and the blurred rail in front of bright water](examples/harbour/crops.png)

*Crops at four times size. Look for lines round the shapes: that is where simple depth haze fails.*

## Tests

```bash
./film-haze test
```

132 tests on small made-up frames. They check the maths (haze only grows with distance, matches a step-by-step sum, changes nothing at zero strength), the edges (error against a known answer, with and without the fix), the border, the grain, banding, sky in every form, look files, resuming, and that sources stay byte for byte the same. The Blender script is not covered by them: it was run by hand for the example.

## Licence

MIT. See [`LICENSE`](LICENSE). There are no third-party assets: see [`ASSETS.md`](ASSETS.md).
