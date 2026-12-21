import re, requests, datetime as dt, json
now = dt.datetime.now(dt.timezone.utc)
# Canadian GDPS: today's 12Z or 00Z folder, hours 006 and 150
print("root:", re.findall(r'href="([^"]+/)"', requests.get("https://dd.weather.gc.ca/", timeout=60).text)[:30])
print("15km:", re.findall(r'href="([^"]+/)"', requests.get("https://dd.weather.gc.ca/today/model_gdps/15km/", timeout=60).text)[:30])
y = (now - dt.timedelta(days=1)).strftime("%Y%m%d")
print("dated:", requests.get(f"https://dd.weather.gc.ca/{y}/WXO-DD/model_gdps/15km/", timeout=60).status_code, re.findall(r'href="([^"]+/)"', requests.get(f"https://dd.weather.gc.ca/{y}/WXO-DD/model_gdps/15km/", timeout=60).text)[:10])
for hh in ("12", "00"):
    b = f"https://dd.weather.gc.ca/{y}/WXO-DD/model_gdps/15km/{hh}/"
    r = requests.get(b + "006/", timeout=60)
    if not r.ok: print(b, r.status_code); continue
    names = sorted(set(re.findall(r'href="([^"]+\.grib2)"', r.text)))
    keep = [n for n in names if re.search(r"Snow|Freez|Rain-Accum|Precip-Accum|Gust|AirTemp-Min|AirTemp_AGL|Pressure_Sfc|AirTemp_IsbL-(1000|0925|0850|0700|0600|0500)|PrecipType|IcePellet", n)]
    print(hh, len(names), "files at 006"); print("\n".join(keep))
    hrs = sorted(set(re.findall(r'href="(\d{3})/"', requests.get(b, timeout=60).text))); print("hours:", hrs[:6], "...", hrs[-6:], len(hrs))
    break
# GFS 12Z or 06Z idx at f006, f012, f150
ymd = (now - dt.timedelta(days=1)).strftime("%Y%m%d")
for z in ("18", "12", "06", "00"):
    u = f"https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{ymd}/{z}/atmos/gfs.t{z}z.pgrb2.0p25.f150.idx"
    if requests.head(u, timeout=30).ok:
        for f in ("006", "009", "012", "150"):
            t = requests.get(u.replace("f150", "f" + f), timeout=60).text
            print("GFS", z, f); print("\n".join(l for l in t.splitlines() if re.search(r":(APCP|CSNOW|CFRZR|CICEP|CRAIN|GUST|TMIN|PRES):(surface|2 m above ground)", l) or re.search(r":TMP:(2 m above ground|(1000|925|850|700|600|500) mb):", l)))
        break
