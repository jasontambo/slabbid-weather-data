import gzip, numpy as np, os, sys, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
d = sorted(os.listdir("out/nbm"))[-1]; p = "out/nbm/" + d; ny, nx = 291, 586
rd = lambda f, sc, off=0: (np.frombuffer(gzip.open(p + "/" + f).read(), "<u2").reshape(ny, nx).astype(float) - off) / sc
st = max(int(f.split(".")[0]) for f in os.listdir(p) if f[0].isdigit())
for name, f, sc, off, vmax in (("snow", "%d.bin.gz" % st, 10, 0, 24), ("wind", "wind-%d.bin.gz" % st, 10, 0, 70), ("rain", "rain-%d.bin.gz" % st, 100, 0, 3)):
    v = rd(f, sc, off); plt.figure(figsize=(12, 6)); plt.imshow(v, vmin=0, vmax=vmax, cmap="turbo", extent=[-125, -66.5, 24, 53]); plt.colorbar(); plt.title("%s %s f%d" % (name, d, st))
    plt.savefig("probe/%s.png" % name, dpi=70); plt.close()
    # zoom on west WI
    y0, x0 = int((53 - 46.5) / .1), int((-95 + 125) / .1); plt.figure(figsize=(8, 6)); plt.imshow(v[y0:y0 + 40, x0:x0 + 70], vmin=0, vmax=vmax, cmap="turbo", extent=[-95, -88, 42.5, 46.5]); plt.colorbar(); plt.plot([-91.39, -91.50], [44.94, 44.81], "kx"); plt.savefig("probe/%s-wi.png" % name, dpi=70); plt.close()
