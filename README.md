# gps-art

Draw a number with your running track. Give it a number and your front door; it fits bold outline digits
onto the real street network around you and routes one continuous loop that draws them, start = finish.
Built for a 41st-birthday run.

![42 drawn through Barcelona (Eixample), 25.9 km](docs/example.jpg)

Ships as a CLI and as an [Agent Skill](https://agentskills.io), so you can just ask your coding agent:
*"make me a GPS-art route that draws 42, starting from my place"*.

## Install the skill

**Claude Code**

```
/plugin marketplace add AlexDobrushskiy/gps-art
/plugin install gps-art@gps-art
```

**Codex, Gemini CLI, Cursor or any Agent Skills client**

```sh
git clone https://github.com/AlexDobrushskiy/gps-art
mkdir -p ~/.agents/skills && cp -r gps-art/skills/gps-art ~/.agents/skills/
```

## Use the CLI directly

Needs [uv](https://docs.astral.sh/uv/) (Python ≥ 3.10).

```sh
uvx --from git+https://github.com/AlexDobrushskiy/gps-art gps-art 42 --home 41.3917,2.1649
# → ./gps-art-42/{index.html, 42-v1.gpx, 42-v2.gpx, 42-v3.gpx, result.json}

gps-art 42 --home 41.3917,2.1649 --max-km 18 --heights-km 1.2,1.5 --radius-km 3 --out /tmp/g42
```

Or install it: `uv tool install git+https://github.com/AlexDobrushskiy/gps-art`.
Set `GPS_ART_HOME=lat,lon` to skip `--home`. A run takes 5–15 minutes; the first one in an area downloads
the street network from OpenStreetMap (Overpass) into `~/.cache/gps-art/`.

Open `index.html` to compare variants (length, digit height, climb, share of cobbles), then import the GPX as a
route into Garmin Connect, Strava, Suunto, COROS, Komoot or any GPX app.

## How it works

1. **Network** (`osm.py`): walkable ways around home from Overpass → graph in local metres. Separately-mapped
   sidewalks get step-across links to the road within 15 m (not on bridges/tunnels); without them the router
   detours to the nearest pedestrian crossing, which shows up as hooks in the drawing.
2. **Glyphs** (`glyphs.py`): block digits 0–9 made of straight edges; every vertex coordinate is a named level
   that may slide ±0.1 of the height. Holes (0 6 8 9) and neighbouring digits are joined by short bridges.
3. **Fit** (`fit.py`): coarse search of centre/rotation/height against per-orientation distance-to-street
   rasters, then coordinate descent over placement and every glyph level, routing each edge with a cost that
   pulls it onto the target line. Score = deviation both ways, normalised by height.
4. **Clean + compose** (`router.py`): replace detours with the direct way when the digit doesn't suffer, then
   walk the loops from the point nearest home, crossing each bridge out and back.

## Known limits

- OpenStreetMap quality decides everything: a missing passage means a detour. Fix by hand in
  [gpx.studio](https://gpx.studio).
- Grid-like neighbourhoods draw best; rivers, big parks and motorways break digits.
- Climb comes from a 90 m DEM and overstates city hills (`--no-elevation` skips it).
- Digits only.

## License

MIT
