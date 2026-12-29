# How it works

## Order of the steps

1. Read the colour frame and turn sRGB codes into linear light. EXR colour is taken as linear already.
2. Smooth the steps of 8-bit skies (`clean.deband`).
3. Work out the haze in front of every depth sample, then bring it to the size of the colour frame.
4. Put the haze on, with edge pixels split into their two sides.
5. Glow, softness, colour split, vignette.
6. Exposure, saturation, highlight roll-off, back to sRGB codes, contrast, lift.
7. Grain, then rounding with a small random offset so that slow gradients do not turn into bands.

## The haze

Light from an object fades as `exp(-density x distance)`. The haze adds its own colour in the place of what was lost.
`visibility` is the distance where 2 percent of the contrast is left, so `density = 3.912 / visibility`. When the air thins
with height, the density along the line of sight has an exact sum, and that is what is used. A test checks it against
adding up 20,000 small steps.

Everything set to `"auto"` is settled once, from up to 8 frames spread over the shot, and then kept for every frame. Settling
it per frame would make the haze flicker. If you add frames to the shot later, the settled values can change and all frames
are done again.

## Traps, and what is done about each

| Trap | What is done |
|---|---|
| **Outlines round objects.** An edge pixel blends near and far colours, but has one depth | Near a jump in haze, the pixel's colour and the depth samples inside it say how much of each side it holds. Each side gets its own haze |
| **Thin wires turn into dots.** A wire narrower than a pixel is hit by some depth samples and missed by others | The same split, helped by a depth pass larger than the picture. `--scale 4` keeps wires even |
| **Three layers in one spot**, such as a cable over a hill under the sky | A neighbour that belongs to neither side is left out, and depth is trusted over colour |
| **Blurred near things glow at the rim.** The blur reaches past the sharp depth outline | The blur size is worked out from the camera's focus data, and the thin haze of near things is spread as far |
| **Sky has no distance** | Infinite, zero, negative, not-a-number and very large depths all count as sky, which gets only a band of haze at the horizon |
| **Coloured frame from the colour split** | Red stays, green and blue are read from further in, so nothing is ever read from outside the picture |
| **Depth and colour of different sizes** | Larger depth is averaged inside each pixel, smaller depth keeps its hard edges. A different shape is an error |
| **Bands in smooth skies** | Random rounding, grain, and optional smoothing of 8-bit sources |
| **Flicker** | One set of settled values per shot, a fixed seed for the depth pass, grain with the same strength and no brightness of its own |
| **Crawling grain** | Every frame has its own pattern, made only from the seed and the frame number. A test looks for any shifted match between frames |

## Memory

`--memory` (4000 MB unless you say otherwise) covers all workers together, plus 150 MB for the main process. The number of
workers is worked out from an estimate per frame: 80 MB, plus 160 bytes per colour pixel, plus 85 bytes per depth sample.
The largest worker used, on made-up frames with `.npy` depth except where it says otherwise:

| Colour | Depth | Measured | Estimate |
|---|---|---|---|
| 960x540 | 1920x1080 | 191 MB | 339 MB |
| 960x540 | 3840x2160 | 594 MB | 868 MB |
| 960x540 | 3840x2160, EXR from Blender (the harbour) | 770 MB | 868 MB |
| 1920x1080 | 1920x1080 | 429 MB | 588 MB |
| 1920x1080 | 3840x2160 | 615 MB | 1117 MB |

It is a plan, not a hard wall: the system does not stop a worker that goes over.

## Carrying on after a stop

Each finished frame has a small key file in `.film-haze/` inside the output folder. The key covers the look, the settled
values, the camera, the name, size and time of both source files, and the version of the maths. A frame is skipped when its key still fits. Frames
are written under a temporary name and renamed when complete, so a stop never leaves half a picture.
