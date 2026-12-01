"""Ежедневное обновление климатического монитора Каракола.

python3 -I update.py            -> data/monitor.json, site/index.html (GitHub Pages), build/artifact.html
Требует data/climate.json (создаётся build_climate.py один раз).
"""
import calendar
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import BASE, DATA, ROOT, fetch, parse_archive  # noqa: E402
from daily import build_obs_index, month_days  # noqa: E402

STATION = "36948"
START = (2026, 8)  # с этого месяца сайт снова публикует данные Каракола
LOCAL = dt.timezone(dt.timedelta(hours=6))  # Asia/Bishkek
MIN_DAYS_FOR_MONTH = 25  # месяц участвует в рекордах, если есть столько суток со средней


def months_between(a, b):
    y, m = a
    while (y, m) <= b:
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def daily_norms(norms, year, month):
    """Нормы для каждого дня месяца: линейная интерполяция между серединами месяцев."""
    def mid(y, m):
        n = calendar.monthrange(y, m)[1]
        return dt.date(y, m, 1) + dt.timedelta(days=(n - 1) / 2)

    out = {"tmin": [], "tavg": [], "tmax": []}
    n = calendar.monthrange(year, month)[1]
    for d in range(1, n + 1):
        date = dt.date(year, month, d)
        c = mid(year, month)
        if date < c:
            py, pm = (year, month - 1) if month > 1 else (year - 1, 12)
            a, b, ma, mb = mid(py, pm), c, pm, month
        else:
            ny, nm = (year, month + 1) if month < 12 else (year + 1, 1)
            a, b, ma, mb = c, mid(ny, nm), month, nm
        w = (date - a).days / (b - a).days
        for key, nk in (("tmin", "tmin9120"), ("tavg", "t9120"), ("tmax", "tmax9120")):
            va, vb = norms[ma - 1][nk], norms[mb - 1][nk]
            out[key].append(round(va + (vb - va) * w, 1))
    return out


def main():
    with open(os.path.join(DATA, "climate.json"), encoding="utf-8") as f:
        clim = json.load(f)
    norms = clim["norms"]

    now_utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    # метеосутки D заканчиваются в 15 UTC; ждём ещё 2 часа, пока данные появятся на сайте
    last_day = (now_utc - dt.timedelta(hours=17)).date()
    end = (last_day.year, last_day.month)

    rows = {}
    for y, m in months_between(START, end):
        n = calendar.monthrange(y, m)[1]
        closed = dt.date(y, m, n) + dt.timedelta(days=7) < last_day
        url = f"{BASE}/weather.php?id={STATION}&bday=1&fday={n}&amonth={m}&ayear={y}&bot=2"
        rows[(y, m)] = parse_archive(fetch(url, f"arch_{STATION}_{y}_{m:02d}.html",
                                           max_age=None if closed else 2 * 3600))
    idx = build_obs_index(rows)

    months = []
    for y, m in months_between(START, end):
        days = month_days(idx, y, m, upto=last_day)
        have = sum(1 for d in days if d["tavg"] is not None or d["tmax"] is not None)
        if have == 0 or (have < 3 and (y, m) != end):
            continue
        dn = daily_norms(norms, y, m)
        for d in days:
            d["norm"] = dn["tavg"][d["d"] - 1]
            d["dev"] = round(d["tavg"] - d["norm"], 1) if d["tavg"] is not None else None
        months.append({"y": y, "m": m, "days": days, "dnorm": dn,
                       "complete": len(days) == calendar.monthrange(y, m)[1]})

    # --- сводка месяца ----------------------------------------------------------------
    for M in months:
        days, m = M["days"], M["m"]
        av = [d for d in days if d["tavg"] is not None]
        pr = [d for d in days if d["prec"] is not None]
        M["n_avg"] = len(av)
        M["tavg"] = round(sum(d["tavg"] for d in av) / len(av), 1) if av else None
        M["norm_part"] = round(sum(d["norm"] for d in av) / len(av), 1) if av else None
        M["dev"] = round(M["tavg"] - M["norm_part"], 1) if av else None
        M["prec"] = round(sum(d["prec"] for d in pr), 1) if pr else None
        M["n_prec"] = len(pr)
        mins = [d for d in days if d["tmin"] is not None]
        maxs = [d for d in days if d["tmax"] is not None]
        lo = min((d["tmin"] for d in mins), default=None)
        hi = max((d["tmax"] for d in maxs), default=None)
        M["low"] = {"v": lo, "d": [d["d"] for d in mins if d["tmin"] == lo]} if mins else None
        M["high"] = {"v": hi, "d": [d["d"] for d in maxs if d["tmax"] == hi]} if maxs else None
        M["norm"] = norms[m - 1]
        M["counts"] = len(av) >= MIN_DAYS_FOR_MONTH

    # --- суточные рекорды: GSOD 1973-1997 + монитор 2026+ --------------------------------
    daily_hist = dict(clim["daily_hist"])  # "YYYY-MM-DD": [tmin, tmax]
    for M in months:
        for d in M["days"]:
            key = f"{M['y']}-{M['m']:02d}-{d['d']:02d}"
            daily_hist[key] = [d["tmin"], d["tmax"]]

    def day_records(m, d, exclude_year=None):
        hi = lo = None
        years = set()
        for key, (mn, mx) in daily_hist.items():
            if int(key[5:7]) != m or int(key[8:10]) != d:
                continue
            yr = int(key[:4])
            if exclude_year and yr == exclude_year:
                continue
            years.add(yr)
            if mx is not None and (hi is None or mx > hi[0] or (mx == hi[0] and yr > hi[1])):
                hi = [mx, yr]
            if mn is not None and (lo is None or mn < lo[0] or (mn == lo[0] and yr > lo[1])):
                lo = [mn, yr]
        return {"hi": hi, "lo": lo, "n": len(years)}

    # --- ряды по месяцам: наблюдения 1879-1997, оценки 1998-2025, монитор 2026+ -----------
    mt, mr = clim["monthly_t"], clim["monthly_r"]
    monitored = {(M["y"], M["m"]): M for M in months}
    for M in months:
        m = M["m"]
        series = []
        for ys, row in mt.items():
            v = row[m - 1]
            if v is not None:
                series.append([int(ys), v["v"], v["src"]])
        for (yy, mm), X in monitored.items():
            if mm == m and X["tavg"] is not None and (X["counts"] or X is M):
                series = [s for s in series if s[0] != yy]
                series.append([yy, X["tavg"], "mon" if X["counts"] else "part"])
        series.sort()
        M["series"] = series
        rseries = [[int(ys), row[m - 1]] for ys, row in mr.items() if row[m - 1] is not None]
        for (yy, mm), X in monitored.items():
            if mm == m and X["prec"] is not None and X["n_prec"] >= MIN_DAYS_FOR_MONTH:
                rseries = [s for s in rseries if s[0] != yy] + [[yy, X["prec"]]]
        rseries.sort()
        M["rseries"] = rseries

        obs = [s for s in series if s[2] in ("obs", "mon")]
        cur = M["tavg"]
        M["rec"] = {
            "warm": max(obs, key=lambda s: s[1]) if obs else None,
            "cold": min(obs, key=lambda s: s[1]) if obs else None,
            "wet": max(rseries, key=lambda s: s[1]) if rseries else None,
            "dry": min(rseries, key=lambda s: s[1]) if rseries else None,
            "rmax": max(([int(ys), row[m - 1]] for ys, row in clim["daily_rmax"].items() if row[m - 1] is not None),
                        key=lambda s: s[1], default=None),
            "t_years": [min(s[0] for s in obs), max(s[0] for s in obs), len(obs)] if obs else None,
            "r_years": [rseries[0][0], rseries[-1][0], len(rseries)] if rseries else None,
        }
        est = [s for s in series if s[2] == "est"]
        M["rec"]["warm_est"] = max(est, key=lambda s: s[1]) if est else None
        M["rec"]["cold_est"] = min(est, key=lambda s: s[1]) if est else None
        if cur is not None:
            others = [s for s in obs if s[0] != M["y"]]
            allyrs = [s for s in series if s[0] != M["y"] and s[2] != "part"]
            M["rank"] = {
                "warmer_obs": sum(1 for s in others if s[1] >= cur), "n_obs": len(others),
                "warmer_all": sum(1 for s in allyrs if s[1] >= cur), "n_all": len(allyrs),
            }
        hi = lo = None
        yrs = set()
        for k, (mn, mx) in daily_hist.items():
            if int(k[5:7]) != m:
                continue
            yrs.add(int(k[:4]))
            if mx is not None and (hi is None or mx > hi[0]):
                hi = [mx, k]
            if mn is not None and (lo is None or mn < lo[0]):
                lo = [mn, k]
        M["absx"] = {"hi": hi, "lo": lo, "years": len(yrs)}
        M["drec"] = [day_records(m, d, exclude_year=None) for d in range(1, calendar.monthrange(M["y"], m)[1] + 1)]
        M["drec_prev"] = [day_records(m, d, exclude_year=M["y"]) for d in range(1, calendar.monthrange(M["y"], m)[1] + 1)]

    out = {
        "generated": dt.datetime.now(LOCAL).strftime("%Y-%m-%d %H:%M"),
        "last_day": max((f"{M['y']}-{M['m']:02d}-{d['d']:02d}" for M in months for d in M["days"]
                         if d["tavg"] is not None or d["tmax"] is not None), default=last_day.isoformat()),
        "station": clim["station"],
        "norms": norms,
        "notes": clim["notes"],
        "months": months,
    }
    with open(os.path.join(DATA, "monitor.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

    with open(os.path.join(ROOT, "template.html"), encoding="utf-8") as f:
        tpl = f.read()
    payload = json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = tpl.replace("/*__DATA__*/null", payload)
    # build/artifact.html — фрагмент для публикации в Claude (обёртку добавляет сама платформа)
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    with open(os.path.join(ROOT, "build", "artifact.html"), "w", encoding="utf-8") as f:
        f.write(page)
    # site/index.html — полноценный документ для GitHub Pages
    os.makedirs(os.path.join(ROOT, "site"), exist_ok=True)
    with open(os.path.join(ROOT, "site", "index.html"), "w", encoding="utf-8") as f:
        f.write('<!doctype html><html lang="ru"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
                '<style>body{margin:0}img{max-width:100%}[hidden]{display:none!important}</style>'
                '</head><body>' + page.replace('<meta charset="utf-8">\n', '', 1) + '</body></html>')

    for M in months:
        print(f"{M['y']}-{M['m']:02d}: дней {len(M['days'])}, средняя {M['tavg']} (норма {M['norm_part']}, "
              f"откл. {M['dev']}), осадки {M['prec']} мм, мин {M['low']}, макс {M['high']}")


if __name__ == "__main__":
    main()
