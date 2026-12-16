import argparse
import calendar
import csv
import math
import os
import re
import shutil
import sys
import time
import unicodedata
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

D = Path("data")
PDFS = D / "pdfs"
XLS = D / "planilhas"
DIARIO = D / "diario.csv"
RESUMO = D / "resumo.csv"

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho",
         "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]


def norm(s):
    s = unicodedata.normalize("NFKD", str(s))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


MES_IDX = {norm(m): i + 1 for i, m in enumerate(MESES)}

URL_ENV = "AGROMET_BASE_URL"


def use(folder, url_env):
    global D, PDFS, XLS, DIARIO, RESUMO, URL_ENV
    D, URL_ENV = Path(folder), url_env
    PDFS, XLS = D / "pdfs", D / "planilhas"
    DIARIO, RESUMO = D / "diario.csv", D / "resumo.csv"


DIARIO_COLS = ["date", "pb", "ur", "pr", "prac", "ev", "evp", "etp", "rs", "i", "n",
               "tmr", "tm", "tmin", "a", "ta", "ta_rep", "fonte", "qc"]
DATA_COLS = ["pb", "ur", "pr", "prac", "ev", "evp", "etp", "rs", "i", "n",
             "tmr", "tm", "tmin", "a", "ta"]
TXT_D = {"date", "fonte", "qc"}

RNG = {"pb": (900, 1070), "ur": (0, 100), "pr": (0, 400), "prac": (0, 400),
       "ev": (0, 30), "evp": (0, 40), "etp": (0, 15), "rs": (0, 1000),
       "i": (0, 15), "n": (0, 10), "tmr": (-15, 40), "tm": (-10, 48),
       "tmin": (-15, 38), "a": (0, 40), "ta_rep": (-12, 42)}

K5 = {"pb": "pb", "ur": "ur", "pr": "pr", "prac": "prac", "ev": "ev", "evp": "evp",
      "etp": "etp", "rs": "rs", "i": "i", "n": "n"}
K6 = {"TmR": "tmr", "TM": "tm", "Tm": "tmin", "A": "a", "TA": "ta_rep"}

RLAB = [
    (r"temperatura media das minimas", "temp_min", -5, 35),
    (r"temperatura media das maximas", "temp_max", 0, 45),
    (r"temperatura minima absoluta", "temp_min_abs", -15, 35),
    (r"temperatura maxima absoluta", "temp_max_abs", 0, 48),
    (r"temperatura media(?! das)", "temp_mean", 0, 40),
    (r"precipitacao pluviometrica", "precip", 0, 900),
    (r"precipitacao acumulada", "precip_acum", 0, 900),
    (r"precipitacao maxima em 24 horas", "precip_max24", 0, 500),
    (r"numero de dias de precipitacao", "precip_days", 0, 31),
    (r"umidade relativa", "ur", 0, 100),
    (r"evaporacao tanque classe a", "evap_tank", 0, 400),
    (r"evaporacao potencial", "etp", 0, 300),
    (r"evapotranspiracao potencial", "etp", 0, 300),
    (r"insolacao total", "insol", 0, 400),
    (r"radiacao solar", "rad", 0, 800),
    (r"nebulosidade", "nebul", 0, 10),
    (r"pressao barometrica", "pressao", 950, 1060),
    (r"velocidade media do vento a 7 m", "vento", 0, 20),
    (r"velocidade maxima do vento", "vento_max", 0, 60),
    (r"numero de dias de geada", "geada_days", 0, 31),
    (r"numero de dias de granizo", "granizo_days", 0, 31),
    (r"numero de dias de orvalho", "orvalho_days", 0, 31),
    (r"numero de dias de nevoeiro", "nevoeiro_days", 0, 31),
]
RKEYS = []
for _, k, _, _ in RLAB:
    if k not in RKEYS:
        RKEYS.append(k)
RES_COLS = ["month", "normal_periodo", "qc"] + [f"{k}_{s}" for k in RKEYS for s in ("mes", "normal")]
TXT_R = {"month", "normal_periodo", "qc"}


def pnum(t):
    if t is None:
        return None
    t = str(t).strip().strip("*").replace(",", ".")
    if t in ("", "-"):
        return None
    if t.count(".") > 1:
        t = re.sub(r"\.{2,}", ".", t)
        if t.count(".") > 1:
            return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def add(a, b, sep=";"):
    if not a:
        return b
    if not b:
        return a
    return a + sep + b


def cluster(words, tol=3.0):
    out, cur, ref = [], [], None
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if ref is None or w["top"] - ref > tol:
            if cur:
                out.append(sorted(cur, key=lambda x: x["x0"]))
            cur, ref = [w], w["top"]
        else:
            cur.append(w)
    if cur:
        out.append(sorted(cur, key=lambda x: x["x0"]))
    return out


def table(words, need, keep, ci):
    lines = cluster(words)
    f = (lambda t: t.strip("*").lower()) if ci else (lambda t: t.strip("*"))
    hi = None
    for i, ln in enumerate(lines):
        if need <= {f(w["text"]) for w in ln}:
            hi = i
            break
    if hi is None:
        return None
    anc = [(f(w["text"]), (w["x0"] + w["x1"]) / 2) for w in lines[hi]
           if f(w["text"]) and f(w["text"]).lower() not in ("dia", "dias")]
    if len(anc) < 4:
        return None
    cx = [a[1] for a in anc]
    gaps = [cx[j + 1] - cx[j] for j in range(len(cx) - 1)]
    rows = {}
    for ln in lines[hi + 1:]:
        first = ln[0]
        if not re.fullmatch(r"\d{1,2}", first["text"]):
            continue
        if (first["x0"] + first["x1"]) / 2 > cx[0]:
            continue
        day = int(first["text"])
        if not 1 <= day <= 31 or day in rows:
            continue
        cells = {}
        for w in ln[1:]:
            c = (w["x0"] + w["x1"]) / 2
            j = min(range(len(cx)), key=lambda k: abs(cx[k] - c))
            near = min([gaps[k] for k in (j - 1, j) if 0 <= k < len(gaps)] or [30])
            if abs(cx[j] - c) > 0.6 * near:
                continue
            cells.setdefault(j, []).append(w["text"])
        rows[day] = {keep[anc[j][0]]: "".join(t) for j, t in cells.items() if anc[j][0] in keep}
    return rows if len(rows) >= 20 else None


def parse_resumo(text, y, m):
    full = norm(text)
    t = full.replace('"', "").replace("\u201c", "").replace("\u201d", "")
    t = re.sub(r"\([^()]{0,60}\)", " ", t)
    t = re.sub(r"\s+", " ", t)
    cut = t.find("datas de ocorrencia")
    if cut > 0:
        t = t[:cut]
    pos = []
    for pat, key, lo, hi in RLAB:
        mt = re.search(pat, t)
        if mt:
            pos.append((mt.start(), mt.end(), key, lo, hi))
    pos.sort()
    row = {c: None for c in RES_COLS}
    row["month"] = f"{y}-{m:02d}"
    row["normal_periodo"] = "1971/00" if y >= 2002 else "1961/90"
    fl = []
    for i, (s, e, key, lo, hi) in enumerate(pos):
        seg = t[e:pos[i + 1][0] if i + 1 < len(pos) else len(t)]
        toks = [x for x in seg.split() if re.search(r"\d", x) and x not in ("-1", "-2", "-1)", "-2)")]
        for tok, suf in zip(toks[:2], ("mes", "normal")):
            v = pnum(tok)
            if v is None:
                fl.append(f"{key}_{suf}_ilegivel")
            elif not lo <= v <= hi:
                fl.append(f"{key}_{suf}_fora")
            else:
                row[f"{key}_{suf}"] = v
    row["qc"] = ";".join(fl)
    return row if sum(1 for k in RKEYS if row[f"{k}_mes"] is not None) >= 8 else None


def build_days(y, m, t5, t6):
    dim = calendar.monthrange(y, m)[1]
    out, prev = [], None
    for d in range(1, dim + 1):
        r = {c: None for c in DIARIO_COLS}
        r["date"] = f"{y}-{m:02d}-{d:02d}"
        r["fonte"] = "pdf"
        fl = []
        for src in (t5, t6):
            if src and d in src:
                for k, v in src[d].items():
                    x = pnum(v)
                    if x is None:
                        if v.strip() not in ("", "-"):
                            fl.append(f"{k}_ilegivel")
                    else:
                        lo, hi = RNG[k]
                        if lo <= x <= hi:
                            r[k] = x
                        else:
                            fl.append(f"{k}_fora")
        tm, tn = r["tm"], r["tmin"]
        if tm is not None and tn is not None and tm < tn:
            fl.append("tm_lt_tmin")
            r["tm"] = r["tmin"] = tm = tn = None
        rep = r["ta_rep"]
        calc = (tm + tn) / 2 if tm is not None and tn is not None else None
        if rep is not None and calc is not None and not (tn - 1 <= rep <= tm + 1):
            fl.append("ta_fora_faixa")
            rep = None
        r["ta"] = rep if rep is not None else calc
        if rep is None and calc is not None:
            fl.append("ta_calc")
        if all(r[c] is None for c in DATA_COLS):
            continue
        sig = tuple(r[c] for c in ("ur", "rs", "i", "n", "ev"))
        if prev == sig and None not in sig:
            fl.append("dup_dia_ant")
        prev = sig
        r["qc"] = ";".join(fl)
        out.append(r)
    return out


def crosscheck(days, res, dim):
    fl = []
    chk = [("pr", "precip", "sum", 1.0), ("ta", "temp_mean", "mean", 0.6),
           ("tm", "temp_max", "mean", 0.5), ("tmin", "temp_min", "mean", 0.5),
           ("ur", "ur", "mean", 1.5), ("rs", "rad", "mean", None),
           ("i", "insol", "sum", None), ("ev", "evap_tank", "sum", None)]
    for k, rk, how, tol in chk:
        off = res.get(f"{rk}_mes")
        vals = [d[k] for d in days if d[k] is not None]
        if off is None or len(vals) < 0.8 * dim:
            continue
        est = sum(vals) if how == "sum" else sum(vals) / len(vals)
        lim = tol if tol else 0.05 * abs(off) + 0.5
        if abs(est - off) > lim:
            fl.append(f"{k}_vs_resumo:{est:.1f}/{off:.1f}")
    return fl


def extract_pdf(path, y, m):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        n = len(pdf.pages)
        order = [i for i in (4, 5, 3) if i < n] + [i for i in range(n) if i not in (3, 4, 5)]
        t5 = t6 = res = None
        for i in order:
            pg = pdf.pages[i]
            if t5 is None or t6 is None:
                words = pg.extract_words(x_tolerance=1.5, y_tolerance=2)
                if t5 is None:
                    t5 = table(words, {"pb", "ur"}, K5, True)
                if t6 is None:
                    t6 = table(words, {"TmR", "TM", "Tm"}, K6, False)
            if res is None:
                tx = pg.extract_text() or ""
                if "numero de dias de geada" in norm(tx):
                    res = parse_resumo(tx, y, m)
            if t5 and t6 and res:
                break
    days = build_days(y, m, t5, t6) if (t5 or t6) else []
    if res:
        res["qc"] = add(res["qc"], ";".join(crosscheck(days, res, calendar.monthrange(y, m)[1])))
    return days, res


def valid_pdf(p):
    if not p.exists() or p.stat().st_size < 5000:
        return False
    with open(p, "rb") as f:
        return f.read(4) == b"%PDF"


def base_url():
    b = os.environ.get(URL_ENV, "").strip()
    f = D / "base_url.txt"
    if not b and f.exists():
        b = f.read_text().strip()
    return b.rstrip("/") if b.startswith("http") else ""


def fetch(y, m, offline):
    dest = PDFS / f"{MESES[m - 1]}{y}.pdf"
    if valid_pdf(dest):
        return dest
    if dest.exists():
        dest.unlink()
    base = base_url()
    if offline or not base:
        if not offline:
            print("  defina AGROMET_BASE_URL ou data/base_url.txt (veja a URL no agromet_old.py)")
        return None
    import requests
    nome = MESES[m - 1]
    cands = []
    for c in [quote(nome), nome.replace("ç", "c"), quote(nome, encoding="latin-1")]:
        if c not in cands:
            cands.append(c)
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 agromet-pelotas"
    for c in cands:
        url = f"{base}/{c}{y}.pdf"
        for att in range(3):
            try:
                r = s.get(url, timeout=60)
            except requests.RequestException:
                time.sleep(2 * (att + 1))
                continue
            if r.status_code == 404:
                break
            if r.status_code == 200 and r.content[:4] == b"%PDF" and len(r.content) > 5000:
                PDFS.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(r.content)
                return dest
            time.sleep(2 * (att + 1))
    return None


def fmt(x):
    if x is None:
        return ""
    if isinstance(x, float):
        s = f"{x:.3f}".rstrip("0").rstrip(".")
        return "0" if s in ("-0", "") else s
    return x


def load(p, cols, key, txt):
    if not p.exists():
        return {}
    with open(p, newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        if set(r.fieldnames or []) != set(cols):
            raise SystemExit(f"{p.name} está em formato antigo. Rode: python3 agromet.py --rebuild")
        out = {}
        for row in r:
            out[row[key]] = {c: (row[c] if c in txt else (float(row[c]) if row[c] not in ("", None) else None))
                             for c in cols}
        return out


def write_csv(p, cols, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for k in sorted(rows):
            w.writerow({c: fmt(rows[k].get(c)) for c in cols})
    tmp.replace(p)


def month_from_name(s):
    n = norm(s).strip()
    for k, v in MES_IDX.items():
        if n.startswith(k):
            return v
    return None


def read_xlsx(path):
    import openpyxl
    fy = re.search(r"(\d{4})", path.stem)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        m = month_from_name(ws.title)
        if not m:
            continue
        ty = re.search(r"(\d{4})", ws.title)
        y = int(ty.group(1)) if ty else (int(fy.group(1)) if fy else None)
        if y is None:
            continue
        rows = list(ws.iter_rows(min_row=1, max_row=60, values_only=True))
        cmap, start, flag = None, 0, ""
        for i, r in enumerate(rows[:12]):
            cells = [str(c).strip().strip("*") if c is not None else "" for c in r]
            if "PR" in cells and "TM" in cells and "Tm" in cells:
                cmap = {cells.index("PR"): "pr", cells.index("TM"): "tm", cells.index("Tm"): "tmin"}
                start = i + 1
                break
        if cmap is None:
            cmap, flag = {1: "pr", 2: "tm", 3: "tmin"}, "xlsx_pos"
        dim = calendar.monthrange(y, m)[1]
        for r in rows[start:]:
            if not r or r[0] is None:
                continue
            dv = pnum(r[0])
            if dv is None or dv != int(dv) or not 1 <= int(dv) <= dim:
                continue
            rec = {c: None for c in DIARIO_COLS}
            rec["date"] = f"{y}-{m:02d}-{int(dv):02d}"
            rec["fonte"] = "xlsx"
            fl = [flag] if flag else []
            for j, k in cmap.items():
                v = pnum(r[j]) if j < len(r) else None
                if v is None:
                    continue
                lo, hi = RNG[k]
                if lo <= v <= hi:
                    rec[k] = v
                else:
                    fl.append(f"{k}_fora")
            if rec["tm"] is not None and rec["tmin"] is not None:
                if rec["tm"] < rec["tmin"]:
                    rec["tm"] = rec["tmin"] = None
                    fl.append("tm_lt_tmin")
                else:
                    rec["ta"] = (rec["tm"] + rec["tmin"]) / 2
                    fl.append("ta_calc")
            if all(rec[c] is None for c in ("pr", "tm", "tmin")):
                continue
            rec["qc"] = ";".join(fl)
            out.append(rec)
    return out


def fill_xlsx(ds, rows):
    for r in rows:
        o = ds.get(r["date"])
        if o is None:
            ds[r["date"]] = r
            continue
        for c in ("pr", "tm", "tmin"):
            if o.get(c) is None and r[c] is not None:
                o[c] = r[c]
                o["fonte"] = add(o.get("fonte"), "xlsx", "+") if "xlsx" not in (o.get("fonte") or "") else o["fonte"]
            elif o.get(c) is not None and r[c] is not None and abs(o[c] - r[c]) > (0.5 if c == "pr" else 1.0):
                o["qc"] = add(o.get("qc"), f"xlsx_{c}_dif")
        if o.get("ta") is None and o.get("tm") is not None and o.get("tmin") is not None:
            o["ta"] = (o["tm"] + o["tmin"]) / 2
            o["qc"] = add(o.get("qc"), "ta_calc")


def process(y, m, ds, rs, offline):
    tag = f"{y}-{m:02d}"
    p = fetch(y, m, offline)
    if p is None:
        print(f"[{tag}] indisponível")
        return False
    try:
        days, res = extract_pdf(p, y, m)
    except Exception as e:
        print(f"[{tag}] erro: {e}")
        return False
    if not days:
        print(f"[{tag}] extração vazia (PDF escaneado ou layout novo)")
        return False
    old = {k: v for k, v in ds.items() if k.startswith(tag + "-")}
    for k in old:
        del ds[k]
    for r in days:
        o = old.get(r["date"])
        if o and "xlsx" in (o.get("fonte") or ""):
            for c in ("pr", "tm", "tmin"):
                if r[c] is None and o.get(c) is not None:
                    r[c] = o[c]
                    r["fonte"] = "pdf+xlsx"
                elif r[c] is not None and o.get(c) is not None and abs(r[c] - o[c]) > (0.5 if c == "pr" else 1.0):
                    r["qc"] = add(r["qc"], f"xlsx_{c}_dif")
        ds[r["date"]] = r
    for k, o in old.items():
        if k not in ds:
            ds[k] = o
    nres = 0
    qc = ""
    if res:
        rs[tag] = res
        nres = sum(1 for k in RKEYS if res[f"{k}_mes"] is not None)
        qc = res["qc"]
    print(f"[{tag}] {len(days)} dias · resumo {nres} campos" + (f" · alerta: {qc}" if qc else ""))
    return True


def months(a, b):
    y, m = a
    while (y, m) <= b:
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def back(t, n):
    k = t[0] * 12 + t[1] - 1 - n
    return k // 12, k % 12 + 1


def ym(s):
    y, m = s.split("-")
    return int(y), int(m)


def audit(ds, rs):
    bad = [(k, v["qc"]) for k, v in sorted(rs.items()) if v.get("qc")]
    print(f"\nresumo: {len(rs)} meses, {len(bad)} com alertas")
    for k, q in bad[:80]:
        print(" ", k, q)
    cnt = {}
    for d, v in ds.items():
        if v.get("qc"):
            cnt[d[:7]] = cnt.get(d[:7], 0) + 1
    print(f"diário: {len(ds)} dias, {len(cnt)} meses com dias sinalizados")
    have = sorted({d[:7] for d in ds})
    if have:
        miss = [f"{y}-{m:02d}" for y, m in months(ym(have[0]), ym(have[-1])) if f"{y}-{m:02d}" not in have]
        print(f"meses sem nenhum dia entre {have[0]} e {have[-1]} ({len(miss)}): {', '.join(miss[:60])}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="a")
    ap.add_argument("--to", dest="b")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--import-xlsx", action="store_true")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--audit", action="store_true")
    a = ap.parse_args()
    D.mkdir(exist_ok=True)
    PDFS.mkdir(parents=True, exist_ok=True)

    if a.rebuild:
        bk = D / f"backup_{datetime.now():%Y%m%d%H%M%S}"
        bk.mkdir()
        for p in (DIARIO, RESUMO):
            if p.exists():
                shutil.copy2(p, bk / p.name)
        print(f"backup em {bk}")
        ds, rs = {}, {}
        items = []
        for p in PDFS.glob("*.pdf"):
            mt = re.fullmatch(r"(\D+)(\d{4})\.pdf", p.name)
            if mt and month_from_name(mt.group(1)):
                items.append((int(mt.group(2)), month_from_name(mt.group(1))))
        for y, m in sorted(items):
            process(y, m, ds, rs, True)
        if XLS.exists():
            for p in sorted(XLS.glob("*.xlsx")):
                rows = read_xlsx(p)
                fill_xlsx(ds, rows)
                print(f"{p.name}: {len(rows)} dias")
        write_csv(DIARIO, DIARIO_COLS, ds)
        write_csv(RESUMO, RES_COLS, rs)
        audit(ds, rs)
        return

    ds = load(DIARIO, DIARIO_COLS, "date", TXT_D)
    rs = load(RESUMO, RES_COLS, "month", TXT_R)

    if a.audit:
        audit(ds, rs)
        return

    if a.import_xlsx:
        for p in sorted(XLS.glob("*.xlsx")):
            rows = read_xlsx(p)
            fill_xlsx(ds, rows)
            print(f"{p.name}: {len(rows)} dias")
        write_csv(DIARIO, DIARIO_COLS, ds)
        audit(ds, rs)
        return

    today = date.today()
    start = ym(a.a) if a.a else (back(ym(max(ds)[:7]), 6) if ds else (1998, 1))
    end = ym(a.b) if a.b else (today.year, today.month)
    try:
        for y, m in months(start, end):
            process(y, m, ds, rs, a.offline)
    finally:
        write_csv(DIARIO, DIARIO_COLS, ds)
        write_csv(RESUMO, RES_COLS, rs)
    audit(ds, rs)


if __name__ == "__main__":
    main()