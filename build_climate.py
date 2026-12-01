"""Однократная сборка климатической базы Каракола -> data/climate.json.

Источники:
  * Летопись pogodaiklimat.ru: среднемесячная температура (1879-1997), осадки (1881-1991),
    макс. суточные осадки — станция Каракол (36948).
  * Летопись соседних станций Кызыл-Суу (36944) и Чолпон-Ата (36934) до 2025 г. —
    для восстановления температуры Каракола в 1998-2025 гг. (регрессия по годам совместных наблюдений).
  * NOAA GSOD (станция 369480, 1973-1997) — суточные макс./мин. для суточных рекордов
    и для перехода от средней температуры к нормам минимума и максимума.
Запуск: python3 -I build_climate.py
"""
import csv
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import BASE, DATA, fetch, parse_history  # noqa: E402

KAR = "36948"
NEIGH = ["36944", "36934"]  # Кызыл-Суу, Чолпон-Ата


def mean(a):
    return sum(a) / len(a) if a else None


def ols(X, y):
    """МНК с константой; X — список строк признаков. Возвращает коэффициенты [b0, b1, ...] и СКО остатков."""
    k = len(X[0]) + 1
    A = [[0.0] * k for _ in range(k)]
    b = [0.0] * k
    for row, t in zip(X, y):
        v = [1.0] + list(row)
        for i in range(k):
            b[i] += v[i] * t
            for j in range(k):
                A[i][j] += v[i] * v[j]
    # Гаусс
    M = [A[i] + [b[i]] for i in range(k)]
    for c in range(k):
        p = max(range(c, k), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        for r in range(k):
            if r != c:
                f = M[r][c] / M[c][c]
                for j in range(c, k + 1):
                    M[r][j] -= f * M[c][j]
    coef = [M[i][k] / M[i][i] for i in range(k)]
    res = [t - (coef[0] + sum(c * x for c, x in zip(coef[1:], row))) for row, t in zip(X, y)]
    se = (sum(r * r for r in res) / max(1, len(res) - k)) ** 0.5
    return coef, se


def f2c(v):
    return round((v - 32) * 5 / 9, 1)


def main():
    T = parse_history(fetch(f"{BASE}/history/{KAR}.htm", f"hist_{KAR}_t.htm"))
    R = parse_history(fetch(f"{BASE}/history/{KAR}_2.htm", f"hist_{KAR}_r.htm"))
    RX = parse_history(fetch(f"{BASE}/history/{KAR}_3.htm", f"hist_{KAR}_rx.htm"))
    NT = {s: parse_history(fetch(f"{BASE}/history/{s}.htm", f"hist_{s}_t.htm")) for s in NEIGH}

    # --- восстановление температуры по соседям -----------------------------------------
    models = {}
    for m in range(12):
        for combo in (tuple(NEIGH), (NEIGH[0],), (NEIGH[1],)):
            X, y = [], []
            for yr in range(1930, 1998):
                k = T.get(yr, [None] * 13)[m]
                xs = [NT[s].get(yr, [None] * 13)[m] for s in combo]
                if k is not None and all(v is not None for v in xs):
                    X.append(xs)
                    y.append(k)
            coef, se = ols(X, y)
            models[(m, combo)] = (coef, se, len(y))

    monthly_t = {}  # год -> [ {v, src, se} ]
    for yr in range(1879, 2026):
        row = []
        for m in range(12):
            k = T.get(yr, [None] * 13)[m]
            if k is not None:
                row.append({"v": k, "src": "obs"})
                continue
            if yr < 1950:
                row.append(None)
                continue
            est = None
            for combo in (tuple(NEIGH), (NEIGH[0],), (NEIGH[1],)):
                xs = [NT[s].get(yr, [None] * 13)[m] for s in combo]
                if all(v is not None for v in xs):
                    coef, se, n = models[(m, combo)]
                    est = {"v": round(coef[0] + sum(c * x for c, x in zip(coef[1:], xs)), 1), "src": "est", "se": round(se, 2)}
                    break
            row.append(est)
        monthly_t[yr] = row

    monthly_r = {yr: [R[yr][m] if yr in R else None for m in range(12)] for yr in range(1881, 1998)}
    daily_rmax = {yr: [RX[yr][m] for m in range(12)] for yr in RX}

    # --- нормы средней температуры и осадков -------------------------------------------
    norms = []
    for m in range(12):
        t61 = [T[y][m] for y in range(1961, 1991) if y in T and T[y][m] is not None]
        t91 = [monthly_t[y][m]["v"] for y in range(1991, 2021) if monthly_t[y][m]]
        n91_obs = sum(1 for y in range(1991, 2021) if monthly_t[y][m] and monthly_t[y][m]["src"] == "obs")
        r61 = [R[y][m] for y in range(1961, 1991) if y in R and R[y][m] is not None]
        norms.append({
            "t6190": round(mean(t61), 1), "t9120": round(mean(t91), 1), "n9120_obs": n91_obs,
            "r6190": round(mean(r61)), "nr": len(r61),
        })

    # --- GSOD: суточная амплитуда и суточные рекорды ------------------------------------
    gsod_days = {}
    for yr in range(1973, 1998):
        try:
            txt = fetch(f"https://www.ncei.noaa.gov/data/global-summary-of-the-day/access/{yr}/{KAR}099999.csv",
                        f"gsod_{yr}.csv")
        except Exception:
            continue
        for row in csv.DictReader(io.StringIO(txt)):
            d = row["DATE"]
            # "*" = экстремум вычислен NOAA по срокам (систематически занижен) — берём только переданные станцией
            tmax = float(row["MAX"]) if row["MAX"].strip() != "9999.9" and not row["MAX_ATTRIBUTES"].strip() else None
            tmin = float(row["MIN"]) if row["MIN"].strip() != "9999.9" and not row["MIN_ATTRIBUTES"].strip() else None
            tavg = float(row["TEMP"]) if row["TEMP"].strip() != "9999.9" else None
            nobs = int(row["TEMP_ATTRIBUTES"].strip() or 0)
            gsod_days[d] = {
                "tmax": f2c(tmax) if tmax is not None else None,
                "tmin": f2c(tmin) if tmin is not None else None,
                "tavg": f2c(tavg) if tavg is not None else None,
                "nobs": nobs,
            }
    amp = []
    for m in range(1, 13):
        up, dn = [], []
        for d, v in gsod_days.items():
            if int(d[5:7]) != m or v["nobs"] < 4 or None in (v["tmax"], v["tmin"], v["tavg"]):
                continue
            if v["tmax"] < v["tavg"] or v["tmin"] > v["tavg"] or v["tmax"] - v["tmin"] > 35:
                continue
            up.append(v["tmax"] - v["tavg"])
            dn.append(v["tavg"] - v["tmin"])
        amp.append({"up": round(mean(up), 2), "dn": round(mean(dn), 2), "n": len(up)})
    for m in range(12):
        n = norms[m]
        n["tmax9120"] = round(n["t9120"] + amp[m]["up"], 1)
        n["tmin9120"] = round(n["t9120"] - amp[m]["dn"], 1)
        n["tmax6190"] = round(n["t6190"] + amp[m]["up"], 1)
        n["tmin6190"] = round(n["t6190"] - amp[m]["dn"], 1)
        n["amp_n"] = amp[m]["n"]
        n["recon_se"] = round(models[(m, tuple(NEIGH))][1], 2)
        n["recon_n"] = models[(m, tuple(NEIGH))][2]

    daily_obs = {}  # "YYYY-MM-DD" -> [tmin, tmax] из GSOD (только правдоподобные)
    for d, v in gsod_days.items():
        mx, mn = v["tmax"], v["tmin"]
        if mx is not None and mn is not None and mx - mn > 35:
            continue
        if mx is not None and not (-40 < mx < 40):
            mx = None
        if mn is not None and not (-45 < mn < 35):
            mn = None
        if mx is None and mn is None:
            continue
        daily_obs[d] = [mn, mx]

    out = {
        "station": {"name": "Каракол", "wmo": KAR, "lat": 42.49, "lon": 78.39, "alt": 1716},
        "norms": norms,
        "monthly_t": {str(k): v for k, v in monthly_t.items()},
        "monthly_r": {str(k): v for k, v in monthly_r.items()},
        "daily_rmax": {str(k): v for k, v in daily_rmax.items()},
        "daily_hist": daily_obs,
        "notes": {
            "t_obs_years": [min(T), max(T)],
            "r_obs_years": [min(R), max(R)],
            "gsod_years": [1973, 1997],
            "gsod_days": len(daily_obs),
        },
    }
    with open(os.path.join(DATA, "climate.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    for m, n in enumerate(norms, 1):
        print(m, n)
    print(out["notes"])


if __name__ == "__main__":
    main()
