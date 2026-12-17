# The corridor: how everything in it was made

![Abandoned hospital corridor in Unreal Engine 5.8](images/horror/corridor.png)

**Every model, wall, door, texture and sticker was made with this kit, on one PC, from a sentence each.** Here are the texts and settings, so that you can make them too. The same text and *seed* give a similar result; on another graphics card small things may differ.

The PC: RTX 5070 Ti (16 GB). Z-Image-Turbo draws the pictures, so everything in the scene may go into a commercial game. The lights, the fog and the camera were set up in Unreal.

## 1. Models

Workflow: **3D 5 - MODEL FROM TEXT**. The same for all: *add_details* on, drawing 1536, *steps* 24, texture 4096.

| Model | Text | kind | drawing *seed* | shape model | detail | triangles | height |
|---|---|---|---|---|---|---|---|
| Nurse | `terrifying tall, thin undead asylum nurse: torn, dirty old-fashioned white nurse dress with apron and cap, the whole face wrapped in stained grey bandages with dark empty eye holes, grey bony arms and long fingers, barefoot, old dark stains on the apron` | person (T pose) | 1 | TripoSG + Direct3D-V3 | 1536 | 120,000 | 1.92 m |
| Wheelchair | `antique hospital wheelchair, rusty iron frame, cracked brown leather seat and back, two large spoked wheels, footrests` | object | 1 | TRELLIS.2 | 1536 | 60,000 | 1.50 m |
| Lamp shade | `old round enamel ceiling lamp, dirty dark green metal shade like a bowl turned upside down, white inside, a bare light bulb, a short metal rod on top` | object | 1 | TRELLIS.2 | 1536 | 60,000 | 1.50 m |
| Porcelain doll | `old porcelain doll sitting upright, cracked white face, black glass eyes, dirty cream lace dress, messy dark hair, legs stretched out forward` | object | 1 | TRELLIS.2 | 1536 | 60,000 | 0.42 m |

**How the nurse moves** (*person: motion from text*, 5 s, *seed* 1). In the picture: `stand`:

```
stand: A person stands hunched forward with hanging arms, the head tilted to one side, twitching slightly.
stalk: A person walks slowly and stiffly forward like a zombie, dragging one foot, arms hanging.
reach: A person leans forward and slowly reaches out with one arm.
```

## 2. Walls

Workflow: **WALL 1**. Five walls, all 3.20 m high and 38 cm thick (*old brick wall*).

**Materials**

| Where | Text | *seed* | area | pixels | *covers_m* |
|---|---|---|---|---|---|
| above: plaster | `old matt sage green painted plaster, aged, cloudy brown stains, fine hairline cracks, small scuffs and chips` | 11 | very large (16 x the area) | 8192 | 2.0 |
| under it: bricks | `old dark brown brick wall with crumbling grey mortar` | 13 | normal | 2048 | 1.5 |
| glaze of the tiles | `smooth cream white glazed ceramic, perfectly plain, yellowed, very fine irregular crackle in the glaze, faint brown dirt specks, no stripes` | 54 | normal | 2048 | 0.8 |
| ceiling | `old stained ceiling plaster, yellowed, peeling paint, water stains` | 15 | large (4 x the area) | 4096 | 2.5 |
| floor, light tile | `old worn cream marble, yellowed, fine scratches, dull` | 51 | normal | 2048 | 1.2 |
| floor, dark tile | `very dark worn black marble with thin grey veins, scratched, dull` | 52 | normal | 2048 | 1.2 |
| under the floor | `rough grey broken concrete screed, dusty` | 53 | normal | 2048 | 1.5 |

**Laying** (*Lay Tiles*, workflow: **WALL 2**)

| | layout | width_cm | height_cm | joint_mm | repeats_m | uneven | cracked | missing | dirt | wet | size | seed |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| wall tiles | straight rows | 15 | 15 | 3 | 3.0 | 0.5 | 0.12 | 0 | 0.6 | 0 | 4096 | 4 |
| floor | checkerboard (two materials) | 30 | 30 | 4 | 3.6 | 0.6 | 0.2 | 0.03 | 0.7 | 0.5 | 8192 | 3 |

**Door and window** (*Doors and Windows from Text*, *seed* 5)

- door: `régi kórházi ajtó, sima fehérre festett acél, koszos, 110x215` (old hospital door, smooth white painted steel, dirty, 110x215)
- window: `öreg, hámló fehér festésű fa ablak, kis osztásokkal, boltíves, 160x230` (old wooden window with peeling white paint, small panes, round arch, 160x230)

**The walls**

| Wall | wide | opening | door open | *seed* |
|---|---|---|---|---|
| `corridor_left_a` | 7.0 m | `door 110x215 at 3.0` | 62° | 11 |
| `corridor_left_b` | 7.0 m | `door 110x215 at 2.2` | 38° | 12 |
| `corridor_right_a` | 7.0 m | `door 110x215 at 4.4` | 0° | 13 |
| `corridor_right_b` | 7.0 m | – | 0° | 14 |
| `corridor_end` | 3.0 m | `window 160x230 at 0.7 sill 60 round arch` | 0° | 15 |

Finish: *lower_height_m* 1.5, *upper_broken* 0.14, *lower_broken* 0.1, *dirt* 0.75, *sticker_count* 7, *line_colour* #1d2a26, *paint_colour* #4a4f46, *skirting_cm* 14.

## 3. Stickers

**Baked into the walls** (*soft (crack, stain, dirt, paint)*, 1024, *seed* 43)

- `hosszú repedés elágazásokkal (170cm)` (long crack with branches)
- `fekete penész foltok a nedvességtől (150cm)` (black mould patches from damp)
- `fekete penész (120cm)` (black mould)
- `régi barna beázás, lefolyó csíkokkal (150cm)` (old brown water damage, running streaks)

**Put on in Unreal (decals)** (*soft (crack, stain, dirt, paint)*, 2048, *seed* 44)

- `GET OUT in dried blood (75cm)`
- `sötét, száradt véres kézlenyomat, lefelé elkenve (28cm)` (dark dried bloody hand print, smeared downwards)
- `dragged dried blood trail (200cm)`
- `five long dark claw scratches gouged deep (60cm)`

## 4. Import and scene in Unreal 5.8

1. Empty project, *Python Editor Script Plugin* on. *Project Settings → Rendering*: Lumen (with hardware ray tracing), Virtual Shadow Maps, Nanite.
2. **Tools → Execute Python Script…** → `unreal-models.py all`, then `unreal-import.py`. The models get Nanite and 4 LODs (100, 50, 20, 8 %), the nurse 4 LODs with her skeleton.
3. The walls go into the level as `BP_…`: two pairs facing each other 3 m apart, the one with the window at the end.

| Light, fog, picture | Setting |
|---|---|
| Lamp | Spot Light, 34 cd, 3300 K, 18° / 53° |
| Bulb | Point Light, 1.4 cd, 3000 K |
| The other two lamps | burnt out, no light |
| Red light behind the door | Point Light, 9 cd, RGB 255 52 26 |
| Moonlight | Directional Light, 0.06, RGB 150 190 255, and Rect Light, 0.9 cd |
| Faint light on the writing | Spot Light, 0.9 cd, 3000 K |
| The red door | open by 7° |
| Fog | Exponential Height Fog, density 0.045, falloff 0.12, Volumetric Fog |
| Picture | Post Process: manual exposure 1.2, film grain 0.28, vignette 0.75, bloom 0.9, contrast 1.12, saturation 0.84 |
| Camera | from the end of the corridor, 1.70 m high, 70° field of view, 3840x2160 |
| Not made with the kit | the cables of the lamps and the black boxes behind the walls (basic Unreal shapes) |

Since these walls were made, the program draws painted steel doors smoother and cleaner, so your door will have fewer spots than the one in the picture.

The night behind the window: Z-Image-Turbo, 1024, *seed* 1: `View out at night: bare black dead trees with twisted branches in dense glowing fog, pale blue moonlight behind them, no ground, no moon visible, soft blurred, gloomy, photograph, monochrome blue`.
