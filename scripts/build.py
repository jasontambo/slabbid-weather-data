#!/usr/bin/env python3
"""Storm totals data for the SlabBid apps (Mixer Update 124, Dec 20 2026).

Three forecasts, each built the same way and each kept as its own published numbers:
  ecmwf  ECMWF IFS open data, 0.1 / 0.25 degree, runs 00 06 12 18 UTC        (Creative Commons BY 4.0)
  gfs    NOAA GFS 0.25 degree on AWS, runs 00 06 12 18 UTC                   (US government, public domain)
  gem    Environment and Climate Change Canada GDPS 15 km, runs 00 12 UTC    (Open Government Licence - Canada)

For the lower 48 and the edge of Canada, on one 0.1 degree grid, from each run's start to every 6-hour mark out to
144 hours (150 for 00Z/12Z runs, so the next run can be set beside it):
  snow   inches on the ground: the run's own snowfall (melted) x a snow ratio from the SAME run's temperatures
         (Kuchera: warmest air from the ground to 500 mb)
  rain   inches of rain (and sleet) from the run's own fields
  ice    inches of freezing rain from the run's own fields
  wind   highest gust, mph       cold   lowest temperature, F
  windb / coldb   each 6-hour block's own highest gust / lowest temperature (for a place's day-by-day list)
How each model gives the split:
  ecmwf  total precipitation minus snowfall, sorted by the run's precipitation type (3, 12 = freezing)
  gfs    the 0-N hour total precipitation, split by the run's own rain / snow / freezing rain / sleet shares
  gem    the run's own snow, freezing rain, rain and ice pellet totals
Nothing is blended, averaged across models or runs, weighted, scored or corrected.

Publishing: one GitHub release per model run (tag <model>-<run>, assets <kind>-<hour>.bin.gz, snow as <hour>.bin.gz),
and latest.json on the release tagged "latest", uploaded last. The newest 3 runs per model are kept.
Files: uint16, north row first, value = number x scale + offset (latest.json "kinds")."""
import sys, os, json, gzip, time, subprocess, re, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import numpy as np, requests, eccodes as ec

OUT = sys.argv[1] if len(sys.argv) > 1 else "out"
REPO = os.environ.get("GITHUB_REPOSITORY", "jasontambo/slabbid-weather-data")
PUBLISH = os.environ.get("PUBLISH") == "1"
ONLY = [m for m in os.environ.get("MODELS", "ecmwf,gfs,gem,nbm").split(",") if m]
FORCE = os.environ.get("FORCE") == "1"
N, S, W, EAST, D = 53.0, 24.0, -125.0, -66.5, 0.1
NY, NX = int(round((N - S) / D)) + 1, int(round((EAST - W) / D)) + 1
LEVELS = [1000, 925, 850, 700, 600, 500]
KINDS = {"snow": {"u": "in", "sc": 10, "off": 0}, "rain": {"u": "in", "sc": 100, "off": 0}, "ice": {"u": "in", "sc": 100, "off": 0},
         "wind": {"u": "mph", "sc": 10, "off": 0}, "cold": {"u": "F", "sc": 10, "off": 600},
         "windb": {"u": "mph", "sc": 1, "off": 0}, "coldb": {"u": "F", "sc": 1, "off": 100},
         "sleet": {"u": "in", "sc": 100, "off": 0}, "chill": {"u": "F", "sc": 10, "off": 600}, "chillb": {"u": "F", "sc": 1, "off": 100}}
KEEP = 3
ses = requests.Session()
ses.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=16))

def get(url, rng=None, tries=6):
    if "dd.weather.gc.ca" in url: tries = min(tries, 3)
    err = None
    for i in range(tries):
        try:
            h = {"Range": "bytes=%d-%d" % rng} if rng else {}
            r = ses.get(url, headers=h, timeout=90)
            if r.status_code in ((206,) if rng else (200,)):
                if rng and len(r.content) != rng[1] - rng[0] + 1: raise IOError("short read")
                return r.content
            err = "HTTP %d" % r.status_code
            if r.status_code == 404 and i >= 1: break
        except Exception as e: err = str(e)
        time.sleep(1 + 2 * i)
    raise IOError("%s: %s" % (url, err))

def exists(url):
    try: return ses.head(url, timeout=30, allow_redirects=True).status_code == 200
    except Exception: return False

def decode(raw):
    g = ec.codes_new_from_message(raw)
    try:
        ni, nj = ec.codes_get(g, "Ni"), ec.codes_get(g, "Nj")
        la0, lo0 = ec.codes_get(g, "latitudeOfFirstGridPointInDegrees"), ec.codes_get(g, "longitudeOfFirstGridPointInDegrees")
        d = ec.codes_get(g, "iDirectionIncrementInDegrees"); jpos = ec.codes_get(g, "jScansPositively")
        v = ec.codes_get_values(g).reshape(nj, ni); units = ec.codes_get(g, "units")
    finally: ec.codes_release(g)
    if jpos: v = v[::-1]; la0 = la0 + (nj - 1) * d          # make the first row the northern one
    return v, la0, lo0, d, units

def window(v, la0, lo0, d):
    """Bilinear read onto our grid."""
    la = N - np.arange(NY) * D; lo = W + np.arange(NX) * D
    y = (la0 - la) / d; x = ((lo - lo0) % 360) / d
    y0 = np.clip(np.floor(y + 1e-6).astype(int), 0, v.shape[0] - 2); x0 = np.floor(x + 1e-6).astype(int) % v.shape[1]
    fy = np.clip(y - y0, 0, 1)[:, None]; fx = np.clip(x - np.floor(x + 1e-6), 0, 1)[None, :]
    x1 = (x0 + 1) % v.shape[1]
    a, b = v[y0][:, x0], v[y0][:, x1]; c, e = v[y0 + 1][:, x0], v[y0 + 1][:, x1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + e * fx) * fy

def nearest(v, la0, lo0, d):
    la = N - np.arange(NY) * D; lo = W + np.arange(NX) * D
    y = np.clip(np.round((la0 - la) / d).astype(int), 0, v.shape[0] - 1); x = np.round(((lo - lo0) % 360) / d).astype(int) % v.shape[1]
    return v[y][:, x]

def mm(v, units):
    u = units.strip()
    return v * 1000.0 if u == "m" or u.startswith("m of") else v

def chill(t_k, w_ms):
    """NWS wind chill (2001 formula, public): deg F from 2 m temperature (K) and 10 m wind (m/s); the plain
    temperature where the formula doesn't apply (above 50 F or wind under 3 mph)"""
    t = (t_k - 273.15) * 1.8 + 32; v = np.maximum(0, w_ms) * 2.23694; vp = np.power(np.maximum(v, 0.0001), 0.16)
    wc = 35.74 + 0.6215 * t - 35.75 * vp + 0.4275 * t * vp
    return np.where((t <= 50) & (v >= 3), np.minimum(wc, t), t)

def ratio(t):
    return np.maximum(0, np.where(t > 271.16, 12 + 2 * (271.16 - t), 12 + (271.16 - t)))

def colmax(t2, levels, sp_hpa):
    tmax = t2.copy()
    for L, t in levels: tmax = np.where(sp_hpa > L, np.maximum(tmax, t), tmax)   # levels under the ground don't count
    return tmax

# ---------------------------------------------------------------- ECMWF
class ECMWF:
    name, every, hours = "ecmwf", 6, None
    ROOTS = ["https://data.ecmwf.int/forecasts", "https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com"]
    def steps(self, run): return list(range(0, 145, 3)) + ([150] if run[8:] in ("00", "12") else [])
    def _base(self, run, res, step, part=""):
        return "/%s/%sz/ifs/%s/oper/%s0000-%dh-oper-fc%s" % (run[:8], run[8:], res, run, step, part)
    def _get(self, path, rng=None):
        err = None
        for root in self.ROOTS * 2:
            try: return get(root + path, rng, tries=2)
            except IOError as e: err = e
        raise err
    def _index(self, run, res, step, part=""):
        return [json.loads(l) for l in self._get(self._base(run, res, step, part) + ".index").decode().splitlines() if l.strip()]
    def _field(self, run, res, step, rec, part=""):
        return decode(self._get(self._base(run, res, step, part) + ".grib2", (rec["_offset"], rec["_offset"] + rec["_length"] - 1)))
    def ready(self, run):
        try: self._get(self._base(run, "0p1", 144, "-sfc") + ".index"); self._get(self._base(run, "0p25", 144) + ".index"); return True
        except IOError: return False
    def one(self, run, step):
        i25 = self._index(run, "0p25", step)
        def rec(ix, p, lv=None):
            for r in ix:
                if r["param"] in (p if isinstance(p, tuple) else (p,)) and (lv is None or r.get("levelist") == str(lv)): return r
            raise IOError("%s %s missing at step %d" % (p, lv, step))
        g = lambda p, lv=None: window(*self._field(run, "0p25", step, rec(i25, p, lv))[:4])
        t2 = g("2t"); tmax = colmax(t2, [(L, g("t", L)) for L in LEVELS], g("sp") / 100.0)
        w10 = np.hypot(g("10u"), g("10v"))
        i1 = self._index(run, "0p1", step, "-sfc")
        pt = nearest(*self._field(run, "0p1", step, rec(i1, "ptype"), "-sfc")[:4])
        if step == 0: z = np.zeros((NY, NX)); return {"sf": z, "tp": z, "pt": pt, "tx": tmax, "g": None, "tn": None, "t2": t2, "w10": w10}
        def acc(p):
            v, a, o, d, u = self._field(run, "0p1", step, rec(i1, p), "-sfc"); return mm(window(v, a, o, d), u)
        return {"sf": acc("sf"), "tp": acc("tp"), "pt": pt, "tx": tmax, "t2": t2, "w10": w10,
                "g": g(("10fg3", "10fg", "10fg6")), "tn": g(("mn2t3", "mn2t6", "mn2t"))}
    def block(self, a, b):
        isf = np.maximum(0, b["sf"] - a["sf"]); liq = np.maximum(0, (b["tp"] - a["tp"]) - isf)
        frz = np.isin(np.rint(b["pt"]), (3, 12)) | np.isin(np.rint(a["pt"]), (3, 12))
        pel = ~frz & (np.isin(np.rint(b["pt"]), (8,)) | np.isin(np.rint(a["pt"]), (8,)))   # ECMWF's own type: ice pellets (sleet)
        return isf, np.where(frz, liq, 0), np.where(frz | pel, 0, liq), np.where(pel, liq, 0)

# ---------------------------------------------------------------- GFS
class GFS:
    name = "gfs"
    ROOT = "https://noaa-gfs-bdp-pds.s3.amazonaws.com"
    def steps(self, run): return list(range(0, 145, 3)) + ([150] if run[8:] in ("00", "12") else [])
    def _url(self, run, step): return "%s/gfs.%s/%s/atmos/gfs.t%sz.pgrb2.0p25.f%03d" % (self.ROOT, run[:8], run[8:], run[8:], step)
    def ready(self, run): return exists(self._url(run, 150 if run[8:] in ("00", "12") else 144) + ".idx")
    def one(self, run, step):
        lines = get(self._url(run, step) + ".idx").decode().splitlines()
        recs = []
        for i, l in enumerate(lines):
            p = l.split(":")
            if len(p) < 7: continue
            end = int(lines[i + 1].split(":")[1]) - 1 if i + 1 < len(lines) else None
            recs.append((p[3], p[4], p[5], int(p[1]), end))
        def pick(var, lev, desc=None):
            c = [r for r in recs if r[0] == var and r[1] == lev and (desc is None or re.search(desc, r[2]))]
            if not c: raise IOError("GFS %s %s %s missing at f%03d" % (var, lev, desc, step))
            r = c[-1] if desc is None else c[0]
            return decode(get(self._url(run, step), (r[3], r[4])))
        w = lambda *a: window(*pick(*a)[:4])
        t2 = w("TMP", "2 m above ground"); tmax = colmax(t2, [(L, w("TMP", "%d mb" % L)) for L in LEVELS], w("PRES", "surface") / 100.0)
        w10 = np.hypot(w("UGRD", "10 m above ground"), w("VGRD", "10 m above ground"))
        if step == 0: z = np.zeros((NY, NX)); return {"tp": z, "f": None, "tx": tmax, "g": None, "tn": None, "t2": t2, "w10": w10}
        fr = {}
        for k in ("CSNOW", "CFRZR", "CICEP", "CRAIN"):
            try: fr[k] = w(k, "surface", r"(hour|day) ave")
            except IOError: fr[k] = w(k, "surface")
        return {"tp": mm(w("APCP", "surface", r"^0-(%d hour|%s day) acc" % (step, str(step // 24) if step % 24 == 0 else "x")), "kg m**-2"), "f": fr, "tx": tmax, "t2": t2, "w10": w10,
                "g": w("GUST", "surface"), "tn": w("TMIN", "2 m above ground")}
    def block(self, a, b):
        liq = np.maximum(0, b["tp"] - a["tp"]); f = b["f"]
        s, z, i, r = (np.clip(f[k], 0, 1) for k in ("CSNOW", "CFRZR", "CICEP", "CRAIN"))
        tot = s + z + i + r
        cold = b["tx"] < 273.15                        # no type given: by the run's own temperatures
        s = np.where(tot > 0, s / np.maximum(tot, 1e-6), np.where(cold, 1, 0)); z = np.where(tot > 0, z / np.maximum(tot, 1e-6), 0)
        i = np.where(tot > 0, i / np.maximum(tot, 1e-6), 0)
        return liq * s, liq * z, liq * np.maximum(0, 1 - s - z - i), liq * i

# ---------------------------------------------------------------- GEM (Canada)
class GEM:
    name = "gem"
    def steps(self, run): return list(range(0, 145, 3)) + ([150] if run[8:] in ("00", "12") else [])
    def _url(self, run, step, var):
        return "https://dd.weather.gc.ca/%s/WXO-DD/model_gdps/15km/%s/%03d/%sT%sZ_MSC_GDPS_%s_LatLon0.15_PT%03dH.grib2" % (run[:8], run[8:], step, run[:8], run[8:], var, step)
    def ready(self, run): return run[8:] in ("00", "12") and exists(self._url(run, 150, "Snow-Accum_Sfc"))
    def one(self, run, step):
        f = lambda var: decode(get(self._url(run, step, var)))
        w = lambda var: window(*f(var)[:4])
        t2 = w("AirTemp_AGL-2m"); tmax = colmax(t2, [(L, w("AirTemp_IsbL-%04d" % L)) for L in LEVELS], w("Pressure_Sfc") / 100.0)
        try: w10 = w("WindSpeed_AGL-10m")
        except IOError: w10 = np.hypot(w("WindU_AGL-10m"), w("WindV_AGL-10m"))
        if step == 0: z = np.zeros((NY, NX)); return {"sn": z, "fz": z, "rn": z, "ip": z, "tx": tmax, "g": None, "tn": None, "t2": t2, "w10": w10}
        acc = {}
        for k, var in (("sn", "Snow-Accum_Sfc"), ("fz", "FreezingRain-Accum_Sfc"), ("rn", "Rain-Accum_Sfc"), ("ip", "IcePellets-Accum_Sfc")):
            v, a, o, d, u = f(var); acc[k] = mm(window(v, a, o, d), u)
            if step == 24 and k == "sn": print("  gem snow units:", u, "grid", d, a, o)
        def first(*vs):
            for v in vs:
                try: return w(v)
                except IOError: pass
            raise IOError("GEM none of %s at %d" % (vs, step))
        return dict(acc, tx=tmax, t2=t2, w10=w10, g=first("WindGust-Max_AGL-10m", "WindGust_AGL-10m"), tn=first("AirTemp-Min_AGL-2m", "AirTemp_AGL-2m"))
    def block(self, a, b):
        d = lambda k: np.maximum(0, b[k] - a[k])
        return d("sn"), d("fz"), d("rn"), d("ip")

# ---------------------------------------------------------------- NOAA National Blend of Models (CONUS, Lambert grid)
class NBM:
    """NOAA's own blend, shown as NOAA publishes it: its own snowfall (ASNOW), precipitation (APCP), ice accretion
    (FICEAC), gusts and 2 m temperature. Mixer only reads it onto the 0.1 degree map grid; nothing is re-weighted."""
    name = "nbm"
    ROOT = "https://noaa-nbm-grib2-pds.s3.amazonaws.com"
    def steps(self, run): return list(range(0, 151, 3))
    def _url(self, run, step): return "%s/blend.%s/%s/core/blend.t%sz.core.f%03d.co.grib2" % (self.ROOT, run[:8], run[8:], run[8:], step)
    def ready(self, run): return exists(self._url(run, 150) + ".idx")
    _map = None
    import threading as _t; _lock = _t.Lock(); del _t
    def _grid(self, raw):
        g = ec.codes_new_from_message(raw)
        try:
            q = {k: ec.codes_get(g, k) for k in ("Nx", "Ny", "LaDInDegrees", "LoVInDegrees", "Latin1InDegrees", "latitudeOfFirstGridPointInDegrees",
                                                  "longitudeOfFirstGridPointInDegrees", "DxInMetres", "DyInMetres", "jScansPositively", "units")}
            v = ec.codes_get_values(g).reshape(q["Ny"], q["Nx"]); miss = ec.codes_get(g, "missingValue")
            if ec.codes_get(g, "alternativeRowScanning"): v = v.copy(); v[1::2] = v[1::2, ::-1]   # NBM stores every other row backwards (eccodes' latitudes/longitudes already allow for it, its values don't)
            with self._lock:
                if self._map is None: self._map = self._mapping(q, g)
        finally: ec.codes_release(g)
        v = np.where(v == miss, np.nan, v)
        return v, q["units"]
    def _mapping(self, q, g):
        R = 6371200.0; p1 = np.radians(q["Latin1InDegrees"]); lo0 = np.radians(q["LoVInDegrees"]); la0 = np.radians(q["LaDInDegrees"])
        n = np.sin(p1); F = np.cos(p1) * np.tan(np.pi / 4 + p1 / 2) ** n / n
        rho = lambda la: R * F / np.tan(np.pi / 4 + la / 2) ** n
        def xy(la, lo):
            t = n * (((lo - lo0) + np.pi) % (2 * np.pi) - np.pi); r = rho(la)
            return r * np.sin(t), rho(la0) - r * np.cos(t)
        x1, y1 = xy(np.radians(q["latitudeOfFirstGridPointInDegrees"]), np.radians(q["longitudeOfFirstGridPointInDegrees"]))
        la = np.radians(N - np.arange(NY) * D)[:, None]; lo = np.radians(W + np.arange(NX) * D)[None, :]
        x, y = xy(la, lo); fi = (x - x1) / q["DxInMetres"]; fj = (y - y1) / q["DyInMetres"]
        if not q["jScansPositively"]: fj = -fj
        # check the projection against the file's own coordinates at a few points
        lats = ec.codes_get_array(g, "latitudes").reshape(q["Ny"], q["Nx"]); lons = ec.codes_get_array(g, "longitudes").reshape(q["Ny"], q["Nx"])
        for (a, b) in ((44.94, -91.39), (30.0, -100.0), (48.0, -120.0)):
            yy, xx = int(round((N - a) / D)), int(round((b - W) / D)); i, j = int(round(fi[yy, xx])), int(round(fj[yy, xx]))
            print("  nbm grid check %.2f,%.2f -> file point %.3f,%.3f" % (a, b, lats[j, i], (lons[j, i] + 180) % 360 - 180))
            if abs(lats[j, i] - a) > 0.05 or abs(((lons[j, i] - b + 180) % 360) - 180) > 0.05: raise IOError("NBM projection check failed")
        ok = (fi >= 0) & (fj >= 0) & (fi <= q["Nx"] - 1) & (fj <= q["Ny"] - 1)
        i0 = np.clip(np.floor(fi).astype(int), 0, q["Nx"] - 2); j0 = np.clip(np.floor(fj).astype(int), 0, q["Ny"] - 2)
        return (i0, j0, np.clip(fi - i0, 0, 1), np.clip(fj - j0, 0, 1), ok)
    def _onto(self, v):
        i0, j0, fx, fy, ok = self._map
        a, b, c, e = v[j0, i0], v[j0, i0 + 1], v[j0 + 1, i0], v[j0 + 1, i0 + 1]
        out = (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + e * fx) * fy
        return np.where(ok, out, np.nan)
    def one(self, run, step):
        if step == 0: return None
        lines = get(self._url(run, step) + ".idx").decode().splitlines()
        recs = []
        for i, l in enumerate(lines):
            p = l.split(":")
            if len(p) < 6: continue
            end = int(lines[i + 1].split(":")[1]) - 1 if i + 1 < len(lines) else None
            recs.append((p[3], p[4], p[5], ":".join(p[6:]), int(p[1]), end))
        def pick(var, lev, when):
            c = [r for r in recs if r[0] == var and r[1] == lev and r[2] == when and r[3].strip() == ""]
            if not c: raise IOError("NBM %s %s %s missing at f%03d" % (var, lev, when, step))
            v, u = self._grid(get(self._url(run, step), (c[0][4], c[0][5]))); return self._onto(v), u
        out = {"g": pick("GUST", "10 m above ground", "%d hour fcst" % step)[0], "t": pick("TMP", "2 m above ground", "%d hour fcst" % step)[0],
               "w": pick("WIND", "10 m above ground", "%d hour fcst" % step)[0]}
        if step % 6 == 0:
            w = "%d-%d hour acc fcst" % (step - 6, step)
            ap, u1 = pick("APCP", "surface", w); sn, u2 = pick("ASNOW", "surface", w); ic, u3 = pick("FICEAC", "surface", w)
            out["r"] = pick("SNOWLR", "surface", "%d hour fcst" % step)[0]
            out["p"] = mm(ap, u1); out["s"] = sn * 1000.0; out["i"] = ic   # NBM: ASNOW in metres (eccodes says "unknown"), FICEAC in mm (kg m-2); checked on the Dec 21 2026 runs
            if step == 24: print("  nbm units: APCP %s, ASNOW %s, FICEAC %s" % (u1, u2, u3))
        return out
    def build(self, run, put, acc):
        st = self.steps(run)
        with ThreadPoolExecutor(8) as ex: got = dict(zip(st[1:], ex.map(lambda s: self.one(run, s), st[1:])))
        for s in st[1:]:
            b = got[s]; z = lambda v: np.nan_to_num(v, nan=0.0)
            gm, tf = z(b["g"]) * 2.23694, np.nan_to_num((b["t"] - 273.15) * 1.8 + 32, nan=200.0)
            acc["wind"] = np.maximum(acc["wind"], gm); acc["cold"] = np.minimum(acc["cold"], tf)
            acc["windb"] = np.maximum(acc["windb"], gm); acc["coldb"] = np.minimum(acc["coldb"], tf)
            wc = np.nan_to_num(chill(b["t"], b["w"]), nan=200.0); acc["chill"] = np.minimum(acc["chill"], wc); acc["chillb"] = np.minimum(acc["chillb"], wc)
            if s % 6 == 0:
                snow_in = np.maximum(0, z(b["s"])) / 25.4                          # NOAA's own snowfall (its own snow ratio)
                ice_in = np.maximum(0, z(b["i"])) / 25.4                           # NOAA's ice accretion
                sr = np.clip(np.nan_to_num(b["r"], nan=10.0), 3.0, 40.0)            # NOAA's own snow-to-liquid ratio
                liq = np.maximum(0, z(b["p"]))
                # rain: the liquid that NOAA's blend doesn't put down as snow or ice (snow water from its own snow and its own snow ratio)
                rain_in = np.maximum(0, liq - np.maximum(0, z(b["s"])) / sr - np.maximum(0, z(b["i"]))) / 25.4
                acc["snow"] += snow_in; acc["ice"] += ice_in; acc["rain"] += rain_in
                for k in KINDS: put(k, s, np.full((NY, NX), 1e9) if k == "sleet" else np.where(self._map[4], acc[k], 1e9))   # outside NOAA Blend's area, and its sleet (not published): no data
                acc["windb"] = np.zeros((NY, NX)); acc["coldb"] = np.full((NY, NX), 200.0); acc["chillb"] = np.full((NY, NX), 200.0)
        return [s for s in st if s >= 6 and s % 6 == 0]

MODELS = {"ecmwf": ECMWF(), "gfs": GFS(), "gem": GEM(), "nbm": NBM()}

def build(model, run):
    t0 = time.time(); M = MODELS[model]; st = M.steps(run)
    with ThreadPoolExecutor(8) as ex: got = dict(zip(st, ex.map(lambda s: M.one(run, s), st)))
    Z = lambda: np.zeros((NY, NX))
    acc = {"snow": Z(), "rain": Z(), "ice": Z(), "wind": Z(), "cold": np.full((NY, NX), 200.0), "windb": Z(), "coldb": np.full((NY, NX), 200.0),
           "sleet": Z(), "chill": np.full((NY, NX), 200.0), "chillb": np.full((NY, NX), 200.0)}
    od = os.path.join(OUT, model, run); os.makedirs(od, exist_ok=True)
    def put(kind, s, val):
        k = KINDS[kind]; q = np.clip(np.round(val * k["sc"] + k["off"]), 0, 65535).astype("<u2")
        with gzip.GzipFile(os.path.join(od, ("%d.bin.gz" % s) if kind == "snow" else "%s-%d.bin.gz" % (kind, s)), "wb", 9, mtime=0) as f: f.write(q.tobytes())
    if hasattr(M, "build"): out = M.build(run, put, acc); report(model, run, t0, acc); return out
    for p, s in zip(st, st[1:]):
        a, b = got[p], got[s]
        sw, ice, rain, slt = M.block(a, b)
        acc["snow"] += sw / 25.4 * ratio((a["tx"] + b["tx"]) / 2); acc["ice"] += ice / 25.4; acc["rain"] += rain / 25.4; acc["sleet"] += slt / 25.4
        wc = chill(b["t2"], b["w10"]); acc["chill"] = np.minimum(acc["chill"], wc); acc["chillb"] = np.minimum(acc["chillb"], wc)
        gm, tf = b["g"] * 2.23694, (b["tn"] - 273.15) * 1.8 + 32
        acc["wind"] = np.maximum(acc["wind"], gm); acc["cold"] = np.minimum(acc["cold"], tf)
        acc["windb"] = np.maximum(acc["windb"], gm); acc["coldb"] = np.minimum(acc["coldb"], tf)
        if s % 6 == 0:
            for k in KINDS: put(k, s, acc[k])
            acc["windb"] = Z(); acc["coldb"] = np.full((NY, NX), 200.0); acc["chillb"] = np.full((NY, NX), 200.0)
    report(model, run, t0, acc)
    return [s for s in st if s >= 6 and s % 6 == 0]

def report(model, run, t0, acc):
    print("%s %s built in %.0fs: deepest snow %.1f in, most rain %.2f, most ice %.2f, most sleet %.2f, top gust %.0f mph, coldest %.0f F, lowest chill %.0f F" %
          (model, run, time.time() - t0, acc["snow"].max(), acc["rain"].max(), acc["ice"].max(), acc["sleet"].max(), acc["wind"].max(), acc["cold"].min(), acc["chill"].min()))
    for n, la, lo in CHECK:
        y, x = int(round((N - la) / D)), int(round((lo - W) / D))
        print("    %-13s snow %5.1f  rain %.2f  ice %.2f  sleet %.2f  gust %3.0f  low %4.0f  chill %4.0f" % (n, acc["snow"][y, x], acc["rain"][y, x], acc["ice"][y, x], acc["sleet"][y, x], acc["wind"][y, x], acc["cold"][y, x], acc["chill"][y, x]))

CHECK = [("Chippewa Fls", 44.94, -91.39), ("Eau Claire", 44.81, -91.50), ("Rice Lake", 45.51, -91.74), ("Minneapolis", 44.98, -93.26),
         ("Des Moines", 41.60, -93.61), ("Madison", 43.07, -89.40), ("Duluth", 46.79, -92.10)]

def gh(*a, check=True):
    r = subprocess.run(["gh", *a], capture_output=True, text=True)
    if check and r.returncode: raise RuntimeError("gh %s: %s" % (" ".join(a[:3]), r.stderr[-400:]))
    return r.stdout

def released():
    out = {}
    try:
        for l in gh("release", "list", "-R", REPO, "-L", "200", "--json", "tagName", "-q", ".[].tagName").split():
            m = re.match(r"^(ecmwf|gfs|gem|nbm)-(\d{10})$", l)
            if m: out.setdefault(m.group(1), set()).add(m.group(2))
    except RuntimeError as e: print(e)
    return out

def from_releases(model, runs):
    """which hours a published run has, read back from its release (when latest.json missed it)"""
    info = {"runs": [], "steps": {}}
    for r in runs:
        names = gh("release", "view", "%s-%s" % (model, r), "-R", REPO, "--json", "assets", "-q", ".assets[].name").split()
        st = sorted({int(n.split(".")[0]) for n in names if re.match(r"^\d+\.bin\.gz$", n)})
        if st: info["runs"].append(r); info["steps"][r] = st
    print(model, "read back from releases:", info["runs"]); return info

def main():
    now = dt.datetime.now(dt.timezone.utc); h = now.replace(minute=0, second=0, microsecond=0, hour=now.hour // 6 * 6)
    have = {} if FORCE else released()
    try: old = json.loads(get("https://github.com/%s/releases/download/latest/latest.json" % REPO, tries=2))
    except Exception: old = {}
    models = dict(old.get("models") or {})
    changed = False
    failed = []
    for model in ONLY:
      try:
          M = MODELS[model]; runs = []
          for k in range(12):
              r = (h - dt.timedelta(hours=6 * k)).strftime("%Y%m%d%H")
              if model == "gem" and r[8:] not in ("00", "12"): continue
              if M.ready(r): runs.append(r)
              if len(runs) == 2: break
          print(model, "complete runs:", runs, "released:", sorted(have.get(model, []))[-4:])
          if not runs: continue
          if runs[0] in have.get(model, set()) and not FORCE:
              print(model, "nothing new")
              if model not in models or (models[model].get("runs") or [None])[0] != runs[0]:
                  models[model] = from_releases(model, [r for r in runs if r in have.get(model, set())]); changed = True
              continue
          info = {"runs": [], "steps": {}}
          for r in runs:
              if r in have.get(model, set()) and not FORCE:
                  prev = (models.get(model) or {}).get("steps", {}).get(r)
                  if prev: info["runs"].append(r); info["steps"][r] = prev; print(model, r, "already published, kept"); continue
              info["steps"][r] = build(model, r); info["runs"].append(r)
              if PUBLISH:
                  tag = "%s-%s" % (model, r); files = sorted(os.listdir(os.path.join(OUT, model, r)))
                  # never delete a live release first: the apps may be reading it. Make it if it isn't there, then
                  # replace its files in place (a rebuild of a published run swaps each file, no gap)
                  if gh("release", "view", tag, "-R", REPO, "--json", "tagName", check=False).strip() == "":
                      gh("release", "create", tag, "-R", REPO, "--title", tag, "--notes", "Storm totals files, %s run %s. Data: %s." % (model.upper(), r, CREDIT[model]), "--latest=false")
                  for i in range(0, len(files), 40):
                      gh("release", "upload", tag, "-R", REPO, "--clobber", *[os.path.join(OUT, model, r, f) for f in files[i:i + 40]])
                  print(model, r, "published", len(files), "files")
          models[model] = info; changed = True
      except Exception as e:
        failed.append(model); print("FAILED", model, repr(e)[:600])   # one forecast failing never holds back the others
    if not changed: print("nothing to publish"); sys.exit(1 if failed else 0)
    meta = {"v": 2, "src": "ECMWF open data (CC BY 4.0); NOAA GFS (public domain); ECCC GDPS (Open Government Licence - Canada)",
            "grid": {"n": N, "w": W, "d": D, "ny": NY, "nx": NX}, "unit": 0.1, "kinds": KINDS, "models": models, "made": now.strftime("%Y-%m-%dT%H:%MZ")}
    if "ecmwf" in models: meta["runs"] = models["ecmwf"]["runs"]; meta["steps"] = models["ecmwf"]["steps"]   # for app builds that know one forecast only
    os.makedirs(OUT, exist_ok=True); json.dump(meta, open(os.path.join(OUT, "latest.json"), "w"))
    if PUBLISH:
        if gh("release", "view", "latest", "-R", REPO, check=False) == "":
            gh("release", "create", "latest", "-R", REPO, "--title", "latest", "--notes", "Which runs are live. Updated by the Storm totals job.", "--latest")
        gh("release", "upload", "latest", "-R", REPO, "--clobber", os.path.join(OUT, "latest.json")); print("latest.json published")
        keep = {m: set(i["runs"]) for m, i in models.items()}
        for m, tags in released().items():
            for r in sorted(tags)[:-KEEP]:
                if r not in keep.get(m, set()): gh("release", "delete", "%s-%s" % (m, r), "-R", REPO, "--yes", "--cleanup-tag", check=False); print("removed", m, r)
    if failed: print("failed this hour:", failed); sys.exit(1)

CREDIT = {"nbm": "NOAA National Blend of Models, public domain", "ecmwf": "ECMWF open data, CC BY 4.0", "gfs": "NOAA GFS, public domain", "gem": "Environment and Climate Change Canada, Open Government Licence - Canada"}
main()
