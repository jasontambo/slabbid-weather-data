import requests, eccodes as ec, numpy as np, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt, os
R = "https://noaa-nbm-grib2-pds.s3.amazonaws.com"; r = "2026122112"
u = "%s/blend.%s/%s/core/blend.t%sz.core.f024.co.grib2" % (R, r[:8], r[8:], r[8:])
x = requests.get(u + ".idx").text.splitlines()
os.makedirs("probe", exist_ok=True)
for var, when in (("ASNOW", "18-24 hour acc fcst"), ("GUST", "24 hour fcst")):
    i = [k for k, l in enumerate(x) if (":%s:" % var) in l and (":%s:" % when) in l and l.endswith(when + ":")][0]
    a = int(x[i].split(":")[1]); b = int(x[i + 1].split(":")[1]) - 1
    g = ec.codes_new_from_message(requests.get(u, headers={"Range": "bytes=%d-%d" % (a, b)}).content)
    for k in ("alternativeRowScanning", "iScansNegatively", "jScansPositively", "jPointsAreConsecutive", "missingValue", "bitmapPresent", "numberOfValues", "numberOfDataPoints", "packingType", "units", "name"):
        try: print(var, k, ec.codes_get(g, k))
        except Exception as e: print(var, k, "?")
    v = ec.codes_get_values(g); print(var, "min", v.min(), "max", v.max(), "nmiss", (v == ec.codes_get(g, "missingValue")).sum())
    nx, ny = ec.codes_get(g, "Nx"), ec.codes_get(g, "Ny"); a2 = v.reshape(ny, nx); a2 = np.where(a2 == ec.codes_get(g, "missingValue"), np.nan, a2)
    plt.figure(figsize=(12, 8)); plt.imshow(a2[::-1], cmap="turbo"); plt.colorbar(); plt.savefig("probe/raw-%s.png" % var, dpi=60); plt.close()
    plt.figure(figsize=(8, 8)); plt.imshow(a2[900:1100, 1300:1500][::-1], cmap="turbo"); plt.colorbar(); plt.savefig("probe/raw-%s-zoom.png" % var, dpi=60); plt.close()
