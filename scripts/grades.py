"""NOAA's own daily grades of the forecasts, for the Storm totals track record (Update 127).

NOAA's Weather Prediction Center grades the models every day: its MODE check compares each model's 24-hour
precipitation forecast with what radar measured (MRMS, then Stage IV two days later) and gives each a CSI score,
ranked on the page "CONUS Daily CSI Ranking". This script only copies NOAA's published numbers for the four
forecasts in Storm totals (ECMWF, GFS, Canadian = "cmc", NOAA Blend = "nbm") at NOAA's half-inch line, for the
Day 1, Day 2 and Day 3 forecasts (lead 24, 48, 72 h). It computes no forecast error of its own: no comparison of
forecasts with observations happens here (see PATENT-GUARDRAILS.md in the Mixer repo, Update 127).

grades.json (release "latest"): {"v": 1, "src": ..., "made": ..., "days": {"YYYYMMDD": {"ecmwf": [d1, d2, d3], ...}}}
A grade NOAA didn't publish is null. Days older than 45 are dropped. The last 3 days are read again (NOAA reruns
them with final rain totals two days later)."""
import datetime as dt, json, os, re, subprocess, sys, time, urllib.request

REPO = "jasontambo/slabbid-weather-data"
PAGE = "https://www.wpc.ncep.noaa.gov/verification/mode/mode.php?vdate=%s&mdl=hpc&ldt=%d&thres=half"
NAMES = {"ecmwf": "ecmwf", "gfs": "gfs", "cmc": "gem", "nbm": "nbm"}
KEEP, BACK, RECHECK = 45, 35, 3

def fetch(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "slabbid-weather-data (info@slabbidpro.com)"}), timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            print("  retry", i + 1, url, e); time.sleep(5 * (i + 1))
    return None

def grades_for(day, lead):
    """NOAA's ranking for one day and lead, or None when that day isn't on the page (yet)"""
    t = fetch(PAGE % (day, lead))
    if not t: return None
    x = re.sub(r"<[^>]+>", " ", t); x = re.sub(r"\s+", " ", x)
    m = re.search(r"ending at 12 UTC on:\s*(\d\d)/(\d\d)/(\d{4})", x)
    if not m or (m.group(3) + m.group(1) + m.group(2)) != day: return None      # the page fell back to another day
    r = re.search(r"CONUS Daily CSI Ranking:(.*?)(Forecasted objects|$)", x)
    if not r: return None
    out = {}
    for name, val in re.findall(r"([a-z0-9_]+)\.{2,}\s*(-?[0-9.]+)", r.group(1)):
        if name in NAMES: v = float(val); out[NAMES[name]] = None if v < 0 else round(v, 3)
    return out

def main():
    old = {}
    try:
        old = json.loads(subprocess.run(["gh", "release", "download", "latest", "-R", REPO, "-p", "grades.json", "-O", "-"], capture_output=True, text=True, check=True).stdout)
    except Exception: pass
    try:
        age = dt.datetime.utcnow() - dt.datetime.strptime(old.get("made", ""), "%Y-%m-%dT%H:%MZ")
        if age < dt.timedelta(hours=6) and not os.environ.get("FORCE_GRADES"): print("grades: checked", age, "ago"); return
    except ValueError: pass
    days = old.get("days", {}); today = dt.datetime.utcnow().date(); changed = False
    for back in range(BACK, -1, -1):
        d = (today - dt.timedelta(days=back)).strftime("%Y%m%d")
        if d in days and back > RECHECK: continue
        row = {m: [None, None, None] for m in NAMES.values()}; got = False
        for i, lead in enumerate((24, 48, 72)):
            g = grades_for(d, lead)
            if g is None: continue
            got = True
            for m, v in g.items(): row[m][i] = v
            time.sleep(1)
        if got and days.get(d) != row: days[d] = row; changed = True; print(d, json.dumps(row))
    cut = (today - dt.timedelta(days=KEEP)).strftime("%Y%m%d")
    days = {d: v for d, v in sorted(days.items()) if d >= cut}
    out = {"v": 1, "src": "NOAA Weather Prediction Center MODE verification, CONUS daily CSI, 0.50 inch, Day 1-3",
           "made": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ"), "days": days}
    os.makedirs("out", exist_ok=True); p = os.path.join("out", "grades.json"); json.dump(out, open(p, "w"), separators=(",", ":"))
    if os.environ.get("PUBLISH") == "1":
        subprocess.run(["gh", "release", "upload", "latest", "-R", REPO, "--clobber", p], check=True); print("grades.json published,", len(days), "days")

if __name__ == "__main__":
    try: main()
    except Exception as e: print("grades failed:", e); sys.exit(0)      # never stop the storm totals job over this
