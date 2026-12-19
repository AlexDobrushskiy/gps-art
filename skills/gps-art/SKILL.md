---
name: gps-art
description: Use when someone wants a GPS-art (Strava-art) running or walking route that draws a number with the track through real streets — a birthday age, a race number, a year — starting and finishing at their home. Generates GPX variants plus a preview page with the gps-art CLI.
---

# GPS-art routes

The `gps-art` CLI fits bold outline digits onto the OpenStreetMap street network around a start point and
routes one continuous loop that draws them, start = finish. Output: 2–3 GPX variants and a self-contained
`index.html` preview (street map, ideal shape dashed, route with arrows and km marks).

## 1. Collect inputs

| Input | Flag | Notes |
|---|---|---|
| Number | positional | Digits 0–9 only. Two digits is the sweet spot; each extra digit adds ~40% distance. |
| Start/finish | `--home lat,lon` | Ask for an address or a dropped pin. Geocode an address with Nominatim (`https://nominatim.openstreetmap.org/search?format=json&limit=1&q=<address>`, send a User-Agent) and confirm the result with the user. Env `GPS_ART_HOME` works too. |
| Longest run they want | `--max-km` | Variants over this are dropped. |
| Digit size | `--heights-km` | Default `1.2,1.5,1.8,2.1`. Bigger digits = cleaner shape but longer track. Smaller for a short run, bigger for a long one. |
| Search area | `--radius-km` | Max distance of the number's centre from home (default 3.8). |

## 2. Run

Needs [uv](https://docs.astral.sh/uv/) and Python ≥ 3.10. No install step:

```sh
uvx --from git+https://github.com/AlexDobrushskiy/gps-art gps-art 42 --home 52.5163,13.3777 --max-km 25 --out gps-art-42
```

A run takes 5–15 minutes (dense cities are slower) and uses up to 8 cores (`--workers`). The first run in an area downloads the street
network from public Overpass servers into `~/.cache/gps-art/` (429/504 retries are built in; wait them out).
Run it in the background and wait rather than polling.

## 3. Present the result

Read `<out>/result.json` (per variant: `len_km`, `H_km` digit height, `gain_m` climb, `cobble_pct`,
`steps_m`, `home_off_m`, `score`; lower score = closer to the ideal shape). Open `<out>/index.html` for the user.
Give a short table of the variants and recommend one: best shape within their distance, fewer cobbles/steps.

Getting the GPX onto a device: import it as a route in Garmin Connect, Strava (route builder → import),
Suunto, COROS, Komoot or any GPX-capable app, then navigate it on the watch.

## 4. When it isn't right

- **No variant under `--max-km`**: lower `--heights-km` (e.g. `0.9,1.1,1.3`) or allow more distance.
- **Shapes look bad / few variants**: widen `--radius-km`, raise `--candidates` (default 16), try other heights.
  Dense grid-like neighbourhoods give the cleanest digits; rivers, parks and motorways break them.
- **A detour or hook in one spot**: usually missing data in OpenStreetMap (an unmapped passage). Fix the GPX
  by hand in [gpx.studio](https://gpx.studio) and, if the path really exists, consider adding it to OSM.
- Climb comes from a 90 m DEM (Open-Meteo) and overstates city hills; `--no-elevation` skips it.
- The route follows every mapped walkable way (footways, steps, service roads). Tell the user to sanity-check
  it on the preview before running it, especially crossings of big roads.
