"""LOWESS (Cleveland 1979) en numpy pur : évite d'embarquer statsmodels/scipy dans l'exe."""
import numpy as np


def _fit_at(x, y, w_rob, x0, k):
    n = len(x)
    p = int(np.searchsorted(x, x0))
    lo = max(0, min(p - k // 2, n - k))
    # glisse la fenêtre jusqu'aux k plus proches voisins
    while lo > 0 and x0 - x[lo - 1] < x[lo + k - 1] - x0:
        lo -= 1
    while lo + k < n and x[lo + k] - x0 < x0 - x[lo]:
        lo += 1
    xs, ys, rs = x[lo:lo + k], y[lo:lo + k], w_rob[lo:lo + k]
    d = np.abs(xs - x0)
    h = d.max()
    if h <= 0:
        return float(np.average(ys, weights=rs)) if rs.sum() > 0 else float(ys.mean())
    w = np.clip(1 - (d / (h * 1.0000001)) ** 3, 0, None) ** 3 * rs
    sw = w.sum()
    if sw <= 0:
        return float(ys.mean())
    xm = (w * xs).sum() / sw
    ym = (w * ys).sum() / sw
    var = (w * (xs - xm) ** 2).sum()
    if var <= 1e-12 * max(1.0, h * h):
        return float(ym)
    slope = (w * (xs - xm) * (ys - ym)).sum() / var
    return float(ym + slope * (x0 - xm))


def lowess(x, y, frac=0.12, it=1, n_eval=1000):
    """Retourne (x_eval, y_lisse). x doit être numérique (ex. mdates.date2num)."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    order = np.argsort(x, kind="mergesort")
    x, y = x[order], y[order]
    n = len(x)
    if n < 3:
        return x, y
    k = min(n, max(3, int(np.ceil(frac * n))))
    idx = np.unique(np.linspace(0, n - 1, min(n, n_eval)).round().astype(int))
    xe = x[idx]
    w_rob = np.ones(n)
    fit = None
    for i in range(it + 1):
        fit = np.array([_fit_at(x, y, w_rob, x0, k) for x0 in xe])
        if i == it:
            break
        resid = y - np.interp(x, xe, fit)
        s = np.median(np.abs(resid))
        if s <= 0:
            break
        u = resid / (6 * s)
        w_rob = np.where(np.abs(u) < 1, (1 - u ** 2) ** 2, 0.0)
    return xe, fit
