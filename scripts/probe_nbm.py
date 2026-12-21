import requests, datetime as dt, sys, eccodes as ec, numpy as np
R = "https://noaa-nbm-grib2-pds.s3.amazonaws.com"
d = dt.datetime.utcnow() - dt.timedelta(hours=4); run = d.strftime("%Y%m%d") + "%02d" % (d.hour // 6 * 6)
for back in range(4):
    t = dt.datetime.strptime(run, "%Y%m%d%H") - dt.timedelta(hours=6 * back); r = t.strftime("%Y%m%d%H")
    u = lambda f: "%s/blend.%s/%s/core/blend.t%sz.core.f%03d.co.grib2" % (R, r[:8], r[8:], r[8:], f)
    if requests.head(u(144) + ".idx").status_code == 200: break
print("run", r)
for f in (1, 6, 36, 39, 42, 144, 150, 168, 264):
    x = requests.get(u(f) + ".idx"); print("== f%03d" % f, x.status_code, len(x.text.splitlines()), "lines")
    for l in x.text.splitlines():
        if any(k in l for k in ("APCP", "ASNOW", "FICEAC", "FRZR", "GUST", "TMIN", "TMP:2 m", "SNOWLR", "PTYPE", "SNOWLVL", "WIND:10")): print("  ", l)
# grid
x = requests.get(u(6) + ".idx").text.splitlines(); i = [k for k, l in enumerate(x) if ":APCP:" in l][0]
a = int(x[i].split(":")[1]); b = int(x[i + 1].split(":")[1]) - 1
g = ec.codes_new_from_message(requests.get(u(6), headers={"Range": "bytes=%d-%d" % (a, b)}).content)
for k in ("gridType", "Nx", "Ny", "LaDInDegrees", "LoVInDegrees", "Latin1InDegrees", "Latin2InDegrees", "latitudeOfFirstGridPointInDegrees", "longitudeOfFirstGridPointInDegrees", "DxInMetres", "DyInMetres", "jScansPositively", "iScansNegatively", "shapeOfTheEarth", "radius", "units"):
    try: print(k, ec.codes_get(g, k))
    except Exception as e: print(k, "?", e)
v = ec.codes_get_values(g); print("values", v.size, np.nanmax(v))
