# Look files

A look is a JSON file. Every setting is optional, and every default means "no change". Start from a named look and change
a few values:

```json
{
  "base": "morning-mist",
  "haze": { "reach": 1.7, "start": 25 },
  "light": { "colour": "#ffc98f" }
}
```

`film-haze looks` lists the named looks. `film-haze looks golden-hour` prints one with every value filled in.
`film-haze lint my-look.json` checks a file and lists every mistake at once. One value can be changed for one run with
`--set haze.reach=0.8`.

Colours are `"#rrggbb"` or three numbers from 0 to 1, both as sRGB. Distances are in metres, or in whatever unit the depth
pass uses.

## haze

| Setting | Range | Default | Meaning |
|---|---|---|---|
| `strength` | 0 to 1 | 0 | 0 is off. It scales the density of the air |
| `visibility` | number or `"auto"` | `"auto"` | the distance where 2 percent of the contrast is left. The most physical control |
| `reach` | 0.05 to 20 | 1 | with `"auto"`: visibility is this many times the depth of the scene. Lower is thicker |
| `start` | 0 or more | 0 | clear air this far in front of the camera |
| `limit` | 0 to 1 | 0.96 | the haziest any object may get, so that far shapes never vanish fully |
| `colour` | colour or `"auto"` | `"auto"` | `"auto"` takes the colour of the sky just above the horizon, once for the whole shot |
| `colour_fallback` | colour | grey blue | used by `"auto"` when no sky is in view |
| `wavelength` | 0 to 2 | 0 | above 0, blue light is lost sooner than red, so far lamps and sunlit faces go warm |

"Depth of the scene" is the distance that 98 percent of the solid pixels are nearer than, over up to 8 frames.

## height

| Setting | Range | Default | Meaning |
|---|---|---|---|
| `amount` | 0 to 1 | 0 | 0 is even air. 1 is haze that thins out fully with height |
| `falloff` | number or `"auto"` | `"auto"` | the climb over which the haze thins to 37 percent. `"auto"` is a tenth of the visibility |
| `base` | number or `"auto"` | `"auto"` | the height where the haze has its full density. `"auto"` is the low end of the scene |

## light

| Setting | Range | Default | Meaning |
|---|---|---|---|
| `amount` | 0 to 1 | 0 | how far the haze shifts toward the light's colour when you look toward it |
| `colour` | colour | warm | the light's colour |
| `direction` | `[x, y, z]` or `"auto"` | `"auto"` | from the scene toward the light, Z up. `"auto"` is the strongest sun lamp in the Blender file |
| `spread` | 0 to 0.98 | 0.7 | near 0 is wide and even, near 1 is a tight patch round the light |

## sky

| Setting | Range | Default | Meaning |
|---|---|---|---|
| `amount` | 0 to 1 | 0.6 | haze over the sky at the horizon. The sky has no distance, so it needs its own amount |
| `horizon` | 0.5 to 90 | 12 | degrees above the horizon where that haze has dropped to 37 percent |

## edges

| Setting | Range | Default | Meaning |
|---|---|---|---|
| `radius` | 0 to 6 | 2 | pixels searched for the two sides of an outline. 3 or 4 helps with motion blur. 0 turns the fix off |
| `blur` | 0 to 3 | 1 | how wide out-of-focus near things are taken to be, as a multiple of what the camera data says |

## glow, lens, tone, grain, clean

| Setting | Range | Default | Meaning |
|---|---|---|---|
| `glow.amount` | 0 to 2 | 0 | light spread from bright areas |
| `glow.threshold` | 0 to 8 | 0.75 | linear brightness where it starts. Finished PNG frames stop at 1 |
| `glow.size` | 0.002 to 0.25 | 0.03 | as a part of the picture height |
| `glow.tint` | colour | warm white | |
| `lens.softness` | 0 to 1 | 0 | a small blur, a little stronger in the corners |
| `lens.split` | 0 to 4 | 0 | colour split in the corners, in pixels at 1080 lines. None in the middle |
| `lens.vignette` | 0 to 1 | 0 | darker corners |
| `tone.exposure` | -4 to 4 | 0 | stops |
| `tone.contrast` | -0.5 to 0.5 | 0 | |
| `tone.saturation` | 0 to 2 | 1 | |
| `tone.lift` | 0 to 0.1 | 0 | raises black a little |
| `tone.roll_off` | 0 to 1 | 0 | eases highlights toward white from lower down |
| `grain.amount` | 0 to 0.2 | 0 | 0.01 is fine grain, 0.03 is strong |
| `grain.size` | 0.5 to 6 | 1.3 | pixels at 1080 lines |
| `grain.colour` | 0 to 1 | 0.15 | 0 is grey grain |
| `grain.seed` | whole number | 1 | |
| `clean.deband` | 0 to 1 | 0 | smooths the steps in flat areas of 8-bit sources before the haze goes on |
