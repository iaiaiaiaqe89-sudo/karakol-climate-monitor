"""Расчёт суточных значений по срочным наблюдениям — по методике климатического монитора pogodaiklimat.ru.

Метеосутки D: с 18 UTC суток D-1 до 15 UTC суток D (8 сроков: 18, 21, 00, 03, 06, 09, 12, 15).
  * средняя  — среднее 8 сроков (одиночные пропуски заполняются линейной интерполяцией по соседним срокам);
  * минимум  — Tmin, переданный в 03 UTC (дублируется в 06 UTC), с проверкой по срочным значениям;
  * максимум — Tmax, переданный в 15 UTC (дублируется в 18 UTC), с проверкой по срочным значениям;
  * осадки   — сумма R за 03 UTC (ночь) и 15 UTC (день); при пропуске берутся дубли из 06 и 18 UTC.
"""
import calendar
import datetime as dt

TERMS = [-6, -3, 0, 3, 6, 9, 12, 15]  # часы относительно 00 UTC суток D


def _precip(row):
    """R в сроке: число, 0 если явно пусто, None если срока нет."""
    if row is None:
        return None
    s = (row.get("R") or "").strip().replace(",", ".")
    if s == "":
        return 0.0
    if s.lower() in ("следы", "сл", "0.0"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def build_obs_index(rows_by_month):
    """rows_by_month: {(год, месяц): [строки parse_archive]} -> {datetime UTC: строка}."""
    idx = {}
    for (y, m), rows in rows_by_month.items():
        for r in rows:
            # архив за январь может содержать строки за 31.12 предыдущего года и наоборот
            yy = y
            if r["m"] == 12 and m == 1:
                yy = y - 1
            elif r["m"] == 1 and m == 12:
                yy = y + 1
            try:
                t = dt.datetime(yy, r["m"], r["d"], r["h"])
            except ValueError:
                continue
            idx[t] = r
    return idx


def day_values(idx, date):
    d0 = dt.datetime(date.year, date.month, date.day)
    times = [d0 + dt.timedelta(hours=h) for h in TERMS]
    temps = [idx[t]["T"] if t in idx and idx[t]["T"] is not None else None for t in times]
    n_real = sum(v is not None for v in temps)

    # интерполяция пропусков (не более 2 сроков подряд), опора — и за пределами окна
    filled = list(temps)
    for i, v in enumerate(filled):
        if v is not None:
            continue
        t = times[i]
        prev = nxt = None
        for k in range(1, 3):
            tp = t - dt.timedelta(hours=3 * k)
            if tp in idx and idx[tp]["T"] is not None:
                prev = (k, idx[tp]["T"])
                break
        for k in range(1, 3):
            tn = t + dt.timedelta(hours=3 * k)
            if tn in idx and idx[tn]["T"] is not None:
                nxt = (k, idx[tn]["T"])
                break
        if prev and nxt and prev[0] + nxt[0] <= 3:
            filled[i] = prev[1] + (nxt[1] - prev[1]) * prev[0] / (prev[0] + nxt[0])
    n_filled = sum(v is not None for v in filled)
    # для экстремумов сайт учитывает и срок 15 UTC предыдущих суток (начало периода ночного Tmin)
    t15 = d0 - dt.timedelta(hours=9)
    term_vals = [v for v in temps if v is not None]
    if t15 in idx and idx[t15]["T"] is not None:
        term_vals.append(idx[t15]["T"])

    def rep(h, key):
        t = d0 + dt.timedelta(hours=h)
        return idx[t][key] if t in idx else None

    # минимум
    tmin_c = [v for v in (rep(3, "Tmin"), rep(6, "Tmin")) if v is not None]
    night = [v for v in temps[:4] if v is not None]  # 18..03 UTC
    tmin = None
    tmin_est = False
    if tmin_c:
        # отбрасываем явные опечатки (минимум выше ночных сроков или ниже их на 15+ градусов)
        good = [v for v in tmin_c if not night or (v <= min(night) + 0.5 and v >= min(night) - 15)]
        tmin = min(good) if good else min(tmin_c)
    if term_vals:
        if tmin is None:
            tmin, tmin_est = min(term_vals), True
        else:
            tmin = min(tmin, min(term_vals))

    # максимум
    tmax_c = [v for v in (rep(15, "Tmax"), rep(18, "Tmax")) if v is not None]
    day = [v for v in temps[4:] if v is not None]  # 03..15 UTC
    tmax = None
    tmax_est = False
    if tmax_c:
        good = [v for v in tmax_c if not day or (v >= max(day) - 0.5 and v <= max(day) + 15)]
        tmax = max(good) if good else max(tmax_c)
    if term_vals:
        if tmax is None:
            tmax, tmax_est = max(term_vals), True
        else:
            tmax = max(tmax, max(term_vals))
    if tmax_est and len(day) < 3:
        tmax = None  # без дневных сроков максимум неизвестен
    if tmin_est and len(night) < 3:
        tmin = None

    # средняя
    tavg = None
    tavg_est = False
    if n_filled == 8:  # одиночные пропуски заполнены интерполяцией
        tavg = sum(filled) / 8
        tavg_est = n_real < 7
    elif n_real >= 7:
        tavg = sum(term for term in temps if term is not None) / n_real
    elif tmin is not None and tmax is not None:
        tavg, tavg_est = None, True  # посчитаем ниже через поправку к (min+max)/2

    # осадки
    r03 = _precip(idx.get(d0 + dt.timedelta(hours=3)))
    r06 = _precip(idx.get(d0 + dt.timedelta(hours=6)))
    r15 = _precip(idx.get(d0 + dt.timedelta(hours=15)))
    r18 = _precip(idx.get(d0 + dt.timedelta(hours=18)))
    night_r = r03 if r03 is not None else r06
    day_r = r15 if r15 is not None else r18
    if night_r is None and day_r is None:
        prec = None
    else:
        prec = (night_r or 0.0) + (day_r or 0.0)
    prec_partial = (night_r is None) != (day_r is None)

    snow = rep(3, "S")
    if snow is None:
        snow = rep(6, "S")

    return {
        "d": date.day, "tmin": tmin, "tmax": tmax, "tavg": tavg, "prec": prec,
        "snow": snow, "n": n_real,
        "est": {"tmin": tmin_est, "tmax": tmax_est, "tavg": tavg_est, "prec": prec_partial},
    }


def month_days(idx, year, month, upto=None):
    last = calendar.monthrange(year, month)[1]
    out = []
    for day in range(1, last + 1):
        date = dt.date(year, month, day)
        if upto and date > upto:
            break
        out.append(day_values(idx, date))
    # средняя для дней без полного набора сроков: (min+max)/2 + средняя поправка месяца
    full = [x for x in out if x["tavg"] is not None and x["tmin"] is not None and x["tmax"] is not None]
    corr = (sum(x["tavg"] - (x["tmin"] + x["tmax"]) / 2 for x in full) / len(full)) if len(full) >= 5 else 0.0
    for x in out:
        if x["tavg"] is None and x["est"]["tavg"] and x["tmin"] is not None and x["tmax"] is not None:
            x["tavg"] = (x["tmin"] + x["tmax"]) / 2 + corr
        elif x["tavg"] is None:
            x["est"]["tavg"] = False
        for k in ("tmin", "tmax", "tavg"):
            if x[k] is not None:
                x[k] = round(x[k], 1)
        if x["prec"] is not None:
            x["prec"] = round(x["prec"], 1)
    return out
