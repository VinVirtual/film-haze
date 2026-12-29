---
name: film-haze
description: Give an already rendered Blender shot, or any render that has a depth pass, real distance haze and a film finish without rendering it again. A Blender script writes the depth (and optional sky mask and height) passes cheaply on the CPU, then a Python tool adds haze that follows distance and height, a haze colour that shifts toward the sun, glow, lens softness, highlight roll-off, steady grain and a slight colour split, all set by a small JSON look file with named looks. Handles the usual faults - outlines round objects, dotted wires, glowing blurred edges, infinite sky, banding and flicker. Resumable, parallel within a memory limit, never overwrites the source, and makes before/after videos, stills and contact sheets. Use when a 3D render looks fake, flat, too clean or too crisp in the distance, or when the user asks for fog, mist, haze, atmosphere, aerial perspective, depth fog, a film look, film grain, bloom or compositing on finished frames.
---

# film-haze

Pipeline: **finished frames** + **depth pass** (from Blender, or your own) -> haze with split edges -> glow, lens, tone, grain -> **new frames**, and before/after pictures.

Skill folder (written `$H` below): this folder. Every command is `$H/film-haze <command>`; add `--help` for its options. Every look setting: `references/looks.md`. The maths, the traps and the memory use: `references/how-it-works.md`.

## Workflow

1. `$H/check_env.sh`. Fix what it reports as MISSING.
2. Ask for, or find: the folder of finished frames (numbered PNG, JPEG, TIFF or EXR), and the `.blend` file they were rendered from. If there is only a video, turn it into frames first: `ffmpeg -i shot.mp4 frames/f_%04d.png`. The frame numbers must match the Blender frame numbers.
3. **Depth passes.** The camera and the animation in the `.blend` must be as they were for the colour frames.
   ```bash
   $H/film-haze passes shot.blend passes/ --sky --scale 4 --samples 1 --frames 1-96
   ```
   CPU only, no light bounces, and the `.blend` file is not saved or changed. It also writes `camera.json` (lens, focus, position, sun). Try one frame first and tell the user how long the rest will take, from that measured time.
   - `--scale 4 --samples 1` keeps wires and railings even. For frames of 1080 lines or more use `--scale 2 --samples 2`, which needs a quarter of the memory.
   - `--sky` gives a soft sky mask. `--height` writes world positions; film-haze can work the height out from `camera.json`, so it is seldom needed.
   - `--clay` is faster in heavy scenes, but leaves cut out of cards become solid cards.
   - No Blender file? Use any depth pass: EXR, `.npy`, or 16-bit PNG with `--depth-range NEAR FAR`. Add `--fov`, `--camera-height` and `--pitch`, and `--depth-kind distance` if the depth runs along the ray.
4. `$H/film-haze inspect frames/ passes/ --look morning-mist`: shows the settled values and how much haze falls at which distance. If the scene depth looks wrong (a huge backdrop, say), set `haze.visibility` in metres yourself.
5. **Pick a look on one frame.** `$H/film-haze looks` lists them.
   ```bash
   $H/film-haze run frames/ passes/ --look golden-hour --out try/ --frames 40
   $H/film-haze compare frames/ try/ --stacked --out try.png
   ```
   **Read the PNG.** Then write a small look file with `"base"` and only the values that change.
6. **Look for faults at pixel size** before doing the whole shot. Pick places where near meets far, thin things cross the sky, and near things are blurred:
   ```bash
   $H/film-haze compare frames/ try/ --crop 300,70,110,70 --crop 80,480,150,60 --zoom 6 --out crops.png
   ```
   Read it. Do not say the edges are clean without having looked.
7. **The whole shot**, into a new folder:
   ```bash
   $H/film-haze run frames/ passes/ --look my-look.json --out finished/ --memory 4000
   ```
   If it stops, run the same command again: finished frames are kept. A changed look redoes them.
8. `$H/film-haze sheet finished/ --out sheet.png` and Read it, to see that the haze is steady over the shot.
9. Hand over: `$H/film-haze video finished/ --out shot.mp4 --fps 24`, and `$H/film-haze compare frames/ finished/ --out before-after.mp4`.

## Choosing values

| The user says | Change |
|---|---|
| "the distance is too crisp / too dark" | lower `haze.reach` (or `haze.visibility`) |
| "everything went grey" | raise `haze.reach`, set `haze.start` to the distance of the main subject, add `tone.contrast` 0.1 |
| "mist only near the ground" | `height.amount` 0.8 to 1, `height.falloff` about the height of the mist |
| "I want to feel the sun" | `light.amount` 0.7 to 0.9, a warm `light.colour`, `glow.amount` 0.7 |
| "the sky lost its colour" | lower `sky.amount` or `sky.horizon` |
| "far hills are brighter than the sky" | lower `haze.limit` or raise `sky.amount` |
| "too much grain" | `grain.amount` 0.005 to 0.01 |

Good haze is easy to overdo. Things near the camera should keep real blacks, and each layer of distance should be a little paler than the one before.

## Troubleshooting

| Problem | Fix |
|---|---|
| dotted wires or railings | make the depth passes again with `--scale 4 --samples 1` |
| a rim round moving things | the colour has motion blur and the depth does not: try `edges.radius` 4 |
| a rim round blurred near things | check that `camera.json` has `dof` for the frame, then try `edges.blur` 1.3 |
| the haze is shifted against the picture | the camera moved since the colour render, or the frame numbers do not match |
| glass, water or mirrors look wrong | depth stops at the first surface, so what is seen through or in it gets the haze of that surface |
| "one frame needs about ... MB" | raise `--memory`, or use a smaller depth pass |
| bands in the sky of the MP4 | keep the grain on, lower `--quality` to 14, or use `video --ten-bit` |
| passes are slow, or the files are huge (about 69 MB a frame at 3840x2160) | `--scale 2`, then `--clay` |

## Rules

- Never write into the folder of the source frames. The tool refuses to, so do not work around it with copies on top of the originals.
- Do not call the result a new render or physically exact. It is a picture treatment: haze does not cast shafts of light or shadows.
- `passes` runs with the scripts stored inside the `.blend` turned off. Leave it so for files from other people.
- Heavy work heats laptops. Keep `--threads` low (the default is 2) unless the user asks for more.
