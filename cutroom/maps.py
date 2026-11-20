"""cutroom map: the regions and points of a map, projected to a 1920x1080 stage for the kit's RouteMap.

  cutroom map us --points "Chicago=41.88,-87.63" "Denver=39.74,-104.99" --out DIR/maps/route.json
  cutroom map world --points "Paris=48.86,2.35" "Tokyo=35.68,139.69" --out DIR/maps/route.json
  cutroom map FILE.geojson|FILE.topojson [--object NAME] [--name-key name] [--projection mercator] --points ... --out F

This is oneshot-video's `scripts/mapsvg.py` (MIT, Karlo Vrancic), brought into the package. `us` is the US states
(us-atlas, Albers equal-area, the lower 48), `world` Natural Earth's countries (an equirectangular fit). It writes
{"paths": {region: "M..."}, "points": {name: [x, y]}}. The dataset is fetched once from jsDelivr and kept beside the
map it made, in the folder of `--out`, so a job's files stay in its folder.

A plan names the file as a RouteMap's `map` (cutroom/plan.py KIT); render.py reads it into the props (inline()), with
`from` and `to` as names of its points or as {"x", "y", "label"}.
"""
import argparse
import json
import math
import sys
import urllib.request
from pathlib import Path

SOURCES = {
    "us": ("https://cdn.jsdelivr.net/npm/us-atlas@3/states-10m.json", "states", "name", "albers"),
    "world": ("https://cdn.jsdelivr.net/npm/world-atlas@2/countries-50m.json", "countries", "name", "equirect"),
}
DROP_US = {"Alaska", "Hawaii", "Puerto Rico", "Guam", "American Samoa", "Commonwealth of the Northern Mariana Islands",
           "United States Virgin Islands"}
W, H, PAD = 1920, 1080, 80
UA = "cutroom/2 (a video editing tool)"


def fetch(url, folder):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / url.rsplit("/", 1)[-1]
    if not p.exists():
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
            p.write_bytes(r.read())
    return json.loads(p.read_text())


def topo_features(topo, obj):
    """A TopoJSON object as [(properties, [polygon rings in lon/lat])]."""
    tf = topo.get("transform")
    arcs = []
    for arc in topo["arcs"]:
        if tf:
            x = y = 0
            pts = []
            for dx, dy in arc:
                x, y = x + dx, y + dy
                pts.append((x * tf["scale"][0] + tf["translate"][0], y * tf["scale"][1] + tf["translate"][1]))
            arcs.append(pts)
        else:
            arcs.append([tuple(p) for p in arc])

    def ring(idx):
        out = []
        for i in idx:
            pts = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(pts if not out else pts[1:])
        return out

    feats = []
    for g in topo["objects"][obj]["geometries"]:
        if g["type"] == "Polygon":
            polys = [g["arcs"]]
        elif g["type"] == "MultiPolygon":
            polys = g["arcs"]
        else:
            continue
        feats.append((g.get("properties", {}), [[ring(r) for r in poly] for poly in polys]))
    return feats


def geo_features(geo):
    feats = []
    for f in geo["features"]:
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"] if g["type"] == "MultiPolygon" else []
        feats.append((f.get("properties", {}), polys))
    return feats


def albers(lon, lat, lat1=29.5, lat2=45.5, lat0=37.5, lon0=-96):
    r = math.radians
    n = (math.sin(r(lat1)) + math.sin(r(lat2))) / 2
    c = math.cos(r(lat1)) ** 2 + 2 * n * math.sin(r(lat1))

    def rho(la):
        return math.sqrt(c - 2 * n * math.sin(r(la))) / n

    th = n * r(lon - lon0)
    return rho(lat) * math.sin(th), -(rho(lat0) - rho(lat) * math.cos(th))


def project_fn(kind):
    if kind == "albers":
        return albers
    if kind == "mercator":
        return lambda lon, lat: (math.radians(lon), -math.log(math.tan(math.pi / 4 + math.radians(max(min(lat, 85), -85)) / 2)))
    return lambda lon, lat: (lon, -lat)


def make(data, obj, key, proj, points, drop=()):
    """{"paths", "points"} of a dataset fitted to the 1920x1080 stage; `points` are {label: (lat, lon)}."""
    feats = topo_features(data, obj or next(iter(data["objects"]))) if data.get("type") == "Topology" else geo_features(data)
    feats = [f for f in feats if f[0].get(key) not in drop]
    P = project_fn(proj)
    proj_feats = [(props.get(key, f"r{i}"), [[[P(lon, lat) for lon, lat in ring] for ring in poly] for poly in polys])
                  for i, (props, polys) in enumerate(feats)]
    xs = [x for _, polys in proj_feats for poly in polys for ring in poly for x, _ in ring]
    ys = [y for _, polys in proj_feats for poly in polys for ring in poly for _, y in ring]
    s = min((W - 2 * PAD) / (max(xs) - min(xs)), (H - 2 * PAD) / (max(ys) - min(ys)))
    ox = (W - s * (max(xs) - min(xs))) / 2 - s * min(xs)
    oy = (H - s * (max(ys) - min(ys))) / 2 - s * min(ys)

    def fit(x, y):
        return round(ox + s * x, 1), round(oy + s * y, 1)

    paths = {}
    for name, polys in proj_feats:
        d = ["M" + "L".join(f"{x},{y}" for x, y in (fit(*q) for q in ring)) + "Z" for poly in polys for ring in poly]
        paths[name] = paths.get(name, "") + "".join(d)
    return {"paths": paths, "points": {label: list(fit(*P(lon, lat))) for label, (lat, lon) in points.items()}}


def inline(props, clip_dir):
    """A RouteMap's props with its `map` read in: `paths` from the file; `from` and `to` written as a name of its
    points become {"x", "y", "label"}. Other props are returned as they are."""
    if not isinstance(props, dict) or "map" not in props:
        return props
    from cutroom.report_opening import find_path

    path = find_path(props["map"], clip_dir, Path(clip_dir).parent.parent)
    data = json.loads(Path(path).read_text())
    out = {k: v for k, v in props.items() if k != "map"}
    out.setdefault("paths", data.get("paths", {}))
    for end in ("from", "to"):
        if isinstance(out.get(end), str) and out[end] in data.get("points", {}):
            x, y = data["points"][out[end]]
            out[end] = {"x": x, "y": y, "label": out[end]}
    return out


def run(argv, as_json=False):
    ap = argparse.ArgumentParser(prog="cutroom map", description=__doc__.split("\n\n")[0])
    ap.add_argument("source", help="us, world, or a .geojson / .topojson file")
    ap.add_argument("--object", help="TopoJSON object name")
    ap.add_argument("--name-key", default="name")
    ap.add_argument("--projection", choices=["albers", "mercator", "equirect"])
    ap.add_argument("--points", nargs="*", default=[], help='"Label=lat,lon"')
    ap.add_argument("--out", required=True)
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    out = Path(args.out).expanduser()
    if args.source in SOURCES:
        url, obj, key, proj = SOURCES[args.source]
        try:
            data = fetch(url, out.parent)
        except OSError as e:
            print(f"could not fetch the {args.source} map from {url}: {e}", file=sys.stderr)
            return 1
    else:
        data, obj, key, proj = json.loads(Path(args.source).read_text()), args.object, args.name_key, "equirect"
    try:
        points = {s.split("=")[0]: tuple(float(v) for v in s.split("=")[1].split(",")) for s in args.points}
    except (IndexError, ValueError):
        print('each point is "Label=lat,lon"', file=sys.stderr)
        return 2
    made = make(data, obj, key, args.projection or proj, points, DROP_US if args.source == "us" else ())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(made))
    if as_json:
        print(json.dumps({"verb": "map", "exit": 0, "files": [str(out)], "warnings": [],
                          "regions": len(made["paths"]), "points": made["points"]}, indent=2))
    else:
        print(f"{out}: {len(made['paths'])} regions, {len(made['points'])} points ({args.projection or proj}); "
              + ", ".join(f"{k} {v}" for k, v in made["points"].items()))
        print(f"files written:\n  {out}")
    return 0
