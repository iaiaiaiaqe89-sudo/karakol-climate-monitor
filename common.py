"""Общие функции: загрузка страниц с кэшем и разбор таблиц pogodaiklimat.ru."""
import html
import os
import re
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
RAW = os.path.join(DATA, "raw")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
BASE = "https://www.pogodaiklimat.ru"


def fetch(url, cache_name=None, max_age=None, binary=False):
    """Скачать URL. Если есть кэш моложе max_age секунд (None = всегда брать кэш) — вернуть его."""
    os.makedirs(RAW, exist_ok=True)
    path = os.path.join(RAW, cache_name) if cache_name else None
    if path and os.path.exists(path):
        if max_age is None or time.time() - os.path.getmtime(path) < max_age:
            with open(path, "rb") as f:
                b = f.read()
            return b if binary else b.decode("utf-8", "replace")
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read()
            break
        except Exception as e:  # noqa
            last = e
            time.sleep(3 * (attempt + 1))
    else:
        if path and os.path.exists(path):  # сеть недоступна — используем старый кэш
            with open(path, "rb") as f:
                b = f.read()
            return b if binary else b.decode("utf-8", "replace")
        raise last
    if path:
        with open(path, "wb") as f:
            f.write(b)
    return b if binary else b.decode("utf-8", "replace")


def _cells(tr):
    out = []
    for m in re.finditer(r"<td([^>]*)>(.*?)</td>", tr, flags=re.S):
        attrs, inner = m.group(1), m.group(2)
        title = re.search(r'title="([^"]*)"', attrs)
        txt = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        out.append((txt, title.group(1) if title else ""))
    return out


def parse_archive(text):
    """Таблица срочных наблюдений weather.php -> список словарей."""
    tables = re.findall(r"<table>(.*?)</table>", text, flags=re.S)
    if len(tables) < 2:
        return []
    times = [_cells(tr) for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tables[0], flags=re.S)][1:]
    data = [_cells(tr) for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tables[1], flags=re.S)][1:]
    rows = []
    for tc, c in zip(times, data):
        try:
            hh = int(tc[0][0])
            d, mo = tc[1][0].split(".")
        except (ValueError, IndexError):
            continue
        if len(c) < 18:
            continue
        rows.append(dict(h=hh, d=int(d), m=int(mo), T=num(c[5][0]), Tmin=num(c[13][0]), Tmax=num(c[14][0]),
                         R=c[15][0], Rt=c[15][1], R24=c[16][0], S=num(c[17][0]), wx=c[3][0]))
    return rows


def parse_history(text):
    """Таблица летописи history/XXXXX.htm -> {год: [12 месяцев + год]} (None = нет данных)."""
    tabs = re.findall(r"<table>(.*?)</table>", text, flags=re.S)

    def rows(tab):
        return [[html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)]
                for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tab, flags=re.S)]

    years = [r[0] if r else "" for r in rows(tabs[0])][1:]
    vals = rows(tabs[1])[1:]
    res = {}
    for y, v in zip(years, vals):
        if not y.isdigit():
            continue
        res[int(y)] = [num(x) for x in v][:13]
    return res


def num(s):
    s = (s or "").strip().replace("+", "").replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    if v <= -999 or v >= 999:
        return None
    return v
