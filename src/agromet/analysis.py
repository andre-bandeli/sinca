import os
import base64, calendar, hashlib, json, math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import requests

D = Path("data")
OUT = D / "painel.html"
MINC = 0.8

META = [
    ("FD", "Dias de geada (TN<0°C)", "Frost days (TN<0°C)", "dias"),
    ("SU", "Dias de verão (TX>25°C)", "Summer days (TX>25°C)", "dias"),
    ("ID", "Dias de gelo (TX<0°C)", "Icing days (TX<0°C)", "dias"),
    ("TR", "Noites tropicais (TN>20°C)", "Tropical nights (TN>20°C)", "dias"),
    ("GSL", "Estação de crescimento (SH jul–jun)", "Growing season length (SH Jul–Jun)", "dias"),
    ("TXx", "Máx. de TX", "Max TX", "°C"),
    ("TNx", "Máx. de TN", "Max TN", "°C"),
    ("TXn", "Mín. de TX", "Min TX", "°C"),
    ("TNn", "Mín. de TN", "Min TN", "°C"),
    ("TN10p", "Noites frias (TN<P10)", "Cool nights (TN<P10)", "%"),
    ("TX10p", "Dias frios (TX<P10)", "Cool days (TX<P10)", "%"),
    ("TN90p", "Noites quentes (TN>P90)", "Warm nights (TN>P90)", "%"),
    ("TX90p", "Dias quentes (TX>P90)", "Warm days (TX>P90)", "%"),
    ("WSDI", "Ondas de calor (≥6d TX>P90)", "Warm spell duration", "dias"),
    ("CSDI", "Ondas de frio (≥6d TN<P10)", "Cold spell duration", "dias"),
    ("DTR", "Amplitude térmica diária", "Diurnal temperature range", "°C"),
    ("Rx1day", "Máx. chuva em 1 dia", "Max 1-day precipitation", "mm"),
    ("Rx5day", "Máx. chuva em 5 dias", "Max 5-day precipitation", "mm"),
    ("SDII", "Intensidade diária (RR≥1mm)", "Simple daily intensity", "mm/dia"),
    ("R10mm", "Dias ≥10 mm", "Days ≥10 mm", "dias"),
    ("R20mm", "Dias ≥20 mm", "Days ≥20 mm", "dias"),
    ("Rnnmm", "Dias ≥50 mm (nn=50)", "Days ≥50 mm (nn=50)", "dias"),
    ("CDD", "Máx. dias secos consecutivos", "Consecutive dry days", "dias"),
    ("CWD", "Máx. dias úmidos consecutivos", "Consecutive wet days", "dias"),
    ("R95pTOT", "Chuva em dias >P95", "Precip. on days >P95", "mm"),
    ("R99pTOT", "Chuva em dias >P99", "Precip. on days >P99", "mm"),
    ("PRCPTOT", "Precipitação total (RR≥1mm)", "Total wet-day precipitation", "mm"),
]
CODES = [m[0] for m in META]

def _num(x):
    if x is None: return None
    if isinstance(x, float) and math.isnan(x): return None
    s = str(x).strip().replace(",", ".")
    if s == "" or s.lower() in ("nan", "none"): return None
    try: return float(s)
    except ValueError: return None

NK = {"precip": "pr", "temp_mean": "ta", "temp_max": "tx", "temp_min": "tn", "ur": "ur", "rad": "rs"}

def load_resumo(f=None):
    f = Path(f) if f else D / "resumo.csv"
    empty = ({}, {}, [])
    if not f.exists(): return empty
    try: r = pd.read_csv(f)
    except Exception: return empty
    if "month" not in r.columns or not len(r): return empty
    r["month"] = r["month"].astype(str).str[:7]
    months, qcl = {}, []
    acc = {mo: {} for mo in range(1, 13)}
    for _, row in r.iterrows():
        mk = row["month"]; d = {}
        for src, key in NK.items():
            v = _num(row.get(f"{src}_mes"))
            if v is not None: d[key] = v * 0.04184 if key == "rs" else v
        v = _num(row.get("precip_max24_mes"))
        if v is not None: d["rx1"] = v
        if "ta" in d and (d["ta"] < d.get("tn", d["ta"]) or d["ta"] > d.get("tx", d["ta"])):
            del d["ta"]
        if d: months[mk] = d
        q = row.get("qc")
        if isinstance(q, str) and q.strip(): qcl.append({"m": mk, "qc": q})
        if "1971" in str(row.get("normal_periodo")):
            mo = int(mk[5:])
            for src, key in NK.items():
                v = _num(row.get(f"{src}_normal"))
                if v is not None: acc[mo].setdefault(key, []).append(v * 0.04184 if key == "rs" else v)
    normals = {mo: {k: float(np.median(v)) for k, v in acc[mo].items()} for mo in acc}
    return months, normals, qcl

def pre_serie(f_pre, limite):
    if not f_pre or not Path(f_pre).exists(): return pd.DataFrame()
    x = pd.read_excel(f_pre, dtype=str)
    for c in x.columns:
        x[c] = pd.to_numeric(x[c].astype(str).str.replace(",", "."), errors="coerce")
    x["date"] = pd.to_datetime(x[["year", "month", "day"]], errors="coerce")
    x = x.dropna(subset=["date"]).drop_duplicates("date").set_index("date").sort_index()
    x = x.rename(columns={"tmax": "tx", "tmin": "tn"})[["tx", "tn"]]
    x.loc[x.tn > x.tx, ["tx", "tn"]] = np.nan
    x = x[x.index < limite].copy()
    x["ta"] = (x.tx + x.tn) / 2
    return x

def ra(doy, lat):
    phi = math.radians(lat)
    dr = 1 + 0.033 * np.cos(2 * np.pi * doy / 365)
    dl = 0.409 * np.sin(2 * np.pi * doy / 365 - 1.39)
    ws = np.arccos(np.clip(-np.tan(phi) * np.tan(dl), -1, 1))
    return 24 * 60 / np.pi * 0.082 * dr * (ws * np.sin(phi) * np.sin(dl) + np.cos(phi) * np.cos(dl) * np.sin(ws))

def load_daily(f_diario, f_resumo, f_pre, base_t, base_p, lat, switch=None):
    df = pd.read_csv(f_diario)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).drop_duplicates("date").sort_values("date").set_index("date")
    df = df.rename(columns={"tm": "tx", "tmin": "tn"})
    for c in ["pr", "tx", "tn", "ta", "ur", "rs"]:
        if c not in df.columns: df[c] = np.nan
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df.loc[(df.pr < 0) | (df.pr > 400), "pr"] = np.nan
    for c in ["tx", "tn", "ta"]:
        df.loc[(df[c] < -15) | (df[c] > 48), c] = np.nan
    df.loc[(df.ur < 0) | (df.ur > 100), "ur"] = np.nan
    df.loc[(df.rs < 0) | (df.rs > 1000), "rs"] = np.nan
    sw = df.tx < df.tn
    df.loc[sw, ["tx", "tn"]] = df.loc[sw, ["tn", "tx"]].values
    mid = (df.tx + df.tn) / 2
    bad = df.ta.isna() | (df.ta < df.tn - .5) | (df.ta > df.tx + .5)
    df["ta"] = df.ta.where(~bad, mid)
    df = df[["pr", "tx", "tn", "ta", "ur", "rs"]]
    start = df.index.min()
    used = start
    pre = pre_serie(f_pre, max(start, pd.Timestamp(switch or start))) if len(df) else pd.DataFrame()
    if len(pre):
        old = pre[pre.index >= start]
        df = pd.concat([pre[pre.index < start], df]).sort_index()
        if len(old):
            df.update(old)
            used = old.index.max() + pd.Timedelta(days=1)
    df = df.reindex(pd.date_range(df.index.min(), df.index.max(), freq="D"))
    df["year"], df["month"], df["doy"] = df.index.year, df.index.month, df.index.dayofyear
    df["eto"] = 0.0023 * 0.408 * ra(df.doy.to_numpy(), lat) * (df.ta + 17.8) * np.sqrt(np.maximum(df.tx - df.tn, 0))
    df["chill"] = (df.tn < 7.2).astype(int)
    df.attrs["switch"] = used.date().isoformat()
    return df

def cal_pct(df, col, q, base_t):
    ref = df[(df.year >= base_t[0]) & (df.year <= base_t[1]) & df[col].notna()]
    d, v = ref.doy.to_numpy(), ref[col].to_numpy()
    out = np.full(367, np.nan)
    for k in range(1, 367):
        dist = np.abs(d - k); dist = np.minimum(dist, 366 - dist)
        w = v[dist <= 2]
        if len(w) >= 20: out[k] = np.percentile(w, q)
    return out

def run_len(b):
    best = c = 0
    for v in b:
        c = c + 1 if v else 0
        best = max(best, c)
    return best

def spells(b):
    tot = r = 0
    for v in b:
        if v: r += 1
        else:
            if r >= 6: tot += r
            r = 0
    return tot + (r if r >= 6 else 0)

def pc(x, thr, gt):
    v = ~np.isnan(x) & ~np.isnan(thr)
    hit = (x > thr) if gt else (x < thr)
    return 100.0 * np.sum(hit[v]) / max(v.sum(), 1)

def gsl(df, y):
    w = df.loc[f"{y}-07-01":f"{y+1}-06-30", "ta"]
    if len(w) < 360 or w.notna().sum() < MINC * 365: return None
    a = w.to_numpy()
    up = np.convolve((a > 5).astype(int), np.ones(6, int), "valid") == 6
    if not up.any(): return None
    st = int(np.argmax(up))
    j0 = int((w.index >= pd.Timestamp(f"{y+1}-01-01")).argmax())
    dn = np.convolve((a < 5).astype(int), np.ones(6, int), "valid") == 6
    cand = np.where(dn & (np.arange(len(dn)) >= j0))[0]
    en = int(cand[0]) if len(cand) else len(a)
    return en - st

def norm_ppf(p):
    if p <= 0: return -6.0
    if p >= 1: return 6.0
    if p == 0.5: return 0.0
    if p < 0.5: return -norm_ppf(1 - p)
    Q = 1 - p
    t = math.sqrt(-2 * math.log(Q))
    c0, c1, c2 = 2.515517, 0.802853, 0.010328
    d1, d2, d3 = 1.432788, 0.189269, 0.001308
    return t - (c0 + c1*t + c2*t**2) / (1 + d1*t + d2*t**2 + d3*t**3)

def spi_spei(m_rows, scales=(1, 3, 6, 12)):
    dates = [r["m"] for r in m_rows]
    n = len(m_rows)
    pr = np.array([r.get("pr") if r.get("pr") is not None else np.nan for r in m_rows], float)
    eto = np.array([r.get("eto") if r.get("eto") is not None else np.nan for r in m_rows], float)
    D_ = pr - eto
    months = np.array([int(d[5:7]) for d in dates])
    out = {}
    for sc in scales:
        pr_s = pd.Series(pr).rolling(sc, min_periods=sc).sum().values
        d_s = pd.Series(D_).rolling(sc, min_periods=sc).sum().values
        spi = np.full(n, np.nan); spei = np.full(n, np.nan)
        for mo in range(1, 13):
            mask = months == mo
            vals = pr_s[mask]; v = ~np.isnan(vals)
            if v.sum() >= 5:
                ranked = pd.Series(vals[v]).rank(method="average").values
                k = v.sum(); pct = (ranked - 0.44) / (k + 0.12)
                z = np.array([norm_ppf(pp) for pp in pct])
                spi[np.where(mask)[0][v]] = z
            vals_d = d_s[mask]; vd = ~np.isnan(vals_d)
            if vd.sum() >= 5:
                ranked = pd.Series(vals_d[vd]).rank(method="average").values
                k = vd.sum(); pct = (ranked - 0.44) / (k + 0.12)
                z = np.array([norm_ppf(pp) for pp in pct])
                spei[np.where(mask)[0][vd]] = z
        out[str(sc)] = {
            "spi": [None if np.isnan(v) else round(float(v), 2) for v in spi],
            "spei": [None if np.isnan(v) else round(float(v), 2) for v in spei],
        }
    return {"dates": dates, "scales": out}

def pettitt_test(values, years):
    x, y = [], []
    for v, yr in zip(values, years):
        if v is not None: x.append(float(v)); y.append(int(yr))
    n = len(x)
    if n < 10: return None
    x = np.array(x, float); U = np.zeros(n)
    for t in range(1, n):
        u = 0.0
        for i in range(t):
            u += np.sum(np.sign(x[t:] - x[i]))
        U[t] = u
    absU = np.abs(U[1:n]); K = float(absU.max()); idx = int(absU.argmax()) + 1
    p = 2.0 * math.exp(-6.0 * K*K / (n**3 + n**2))
    if p > 1.0: p = 1.0
    return {"K": round(K, 1), "p": round(p, 4), "change_year": y[idx], "n": n}

def monthly(df, res):
    rows = []
    for (y, m), s in df.groupby(["year", "month"]):
        dim = pd.Period(f"{y}-{m:02d}").days_in_month
        mk = f"{y}-{m:02d}"
        ok = lambda c: s[c].notna().sum() >= MINC * dim
        r = {"m": mk, "pr": s.pr.sum() if ok("pr") else None, "ta": s.ta.mean() if ok("ta") else None,
             "tx": s.tx.mean() if ok("tx") else None, "tn": s.tn.mean() if ok("tn") else None,
             "ur": s.ur.mean() if ok("ur") else None, "rs": s.rs.mean() * 0.04184 if ok("rs") else None,
             "eto": s.eto.sum() if ok("ta") else None, "rx1": s.pr.max() if ok("pr") else None,
             "hot": int(s.hot.sum()) if ok("tx") else None, "cold": int(s.cold.sum()) if ok("tn") else None,
             "chill_m": int(s.chill.sum()) if "chill" in s.columns and ok("tn") else None}
        rm = res.get(mk, {})
        for k in ["pr", "ta", "tx", "tn", "ur", "rs", "rx1"]:
            if rm.get(k) is not None: r[k] = rm[k]
        if any(r[k] is not None for k in ["pr", "ta", "tx", "tn", "ur", "rs"]): rows.append(r)
    seen = {r["m"] for r in rows}
    for mk, rm in res.items():
        if mk not in seen:
            rows.append({"m": mk, "pr": rm.get("pr"), "ta": rm.get("ta"), "tx": rm.get("tx"), "tn": rm.get("tn"),
                         "ur": rm.get("ur"), "rs": rm.get("rs"), "eto": None, "rx1": rm.get("rx1"), "hot": None, "cold": None})
    rows.sort(key=lambda r: r["m"]); return rows

def annual(df, th, base_p):
    ref = df[(df.year >= base_p[0]) & (df.year <= base_p[1])]
    wet = ref.pr[ref.pr >= 1]
    p95, p99 = wet.quantile(.95), wet.quantile(.99)
    out = []
    for y, s in df.groupby("year"):
        dim = 366 if calendar.isleap(y) else 365
        r = {c: None for c in CODES}; r["year"] = int(y)
        pr, tx, tn, doy = (s[c].to_numpy() for c in ("pr", "tx", "tn", "doy"))
        if (~np.isnan(tx) & ~np.isnan(tn)).sum() >= MINC * dim:
            r.update(FD=int((tn < 0).sum()), SU=int((tx > 25).sum()), ID=int((tx < 0).sum()),
                     TR=int((tn > 20).sum()), TXx=np.nanmax(tx), TNx=np.nanmax(tn), TXn=np.nanmin(tx), TNn=np.nanmin(tn),
                     DTR=np.nanmean(tx - tn), TX90p=pc(tx, th["tx90"][doy], 1), TX10p=pc(tx, th["tx10"][doy], 0),
                     TN90p=pc(tn, th["tn90"][doy], 1), TN10p=pc(tn, th["tn10"][doy], 0),
                     WSDI=spells(tx > th["tx90"][doy]), CSDI=spells(tn < th["tn10"][doy]), GSL=gsl(df, y))
        if (~np.isnan(pr)).sum() >= MINC * dim:
            w = pr[pr >= 1]
            r.update(Rx1day=np.nanmax(pr), Rx5day=pd.Series(pr).rolling(5, min_periods=5).sum().max(),
                     SDII=w.mean() if len(w) else None, R10mm=int((pr >= 10).sum()), R20mm=int((pr >= 20).sum()),
                     Rnnmm=int((pr >= 50).sum()), CDD=run_len(pr < 1), CWD=run_len(pr >= 1),
                     R95pTOT=w[w > p95].sum(), R99pTOT=w[w > p99].sum(), PRCPTOT=w.sum())
        out.append(r)
    return out

def agro(df):
    out = []
    for y, s in df.groupby("year"):
        dim = 366 if calendar.isleap(y) else 365
        tm = (s.tx + s.tn) / 2
        r = {"year": int(y)}
        if tm.notna().sum() >= MINC * dim:
            fr = s.doy[s.tn < 0]
            r.update(
                gdd5=float(np.maximum(tm - 5, 0).sum()),
                gdd10=float(np.maximum(tm - 10, 0).sum()),
                gdd15=float(np.maximum(tm - 15, 0).sum()),
                chill=int((s.tn < 7.2).sum()),
                fd=int((s.tn < 0).sum()),
                first=int(fr.min()) if len(fr) else None,
                last=int(fr.max()) if len(fr) else None,
                heat30=int((s.tx > 30).sum()),
                heat35=int((s.tx > 35).sum()),
                txm=round(float(s.tx.mean()), 2),
                tnm=round(float(s.tn.mean()), 2),
            )
            ms = s.loc[(s.month >= 5) & (s.month <= 9), "tn"]
            t5 = float(ms.mean()) if ms.notna().sum() >= 100 else None
            t12 = float(s.tn.mean()) if s.tn.notna().sum() >= MINC * dim else None
            if t5 is not None and t12 is not None:
                hf_dam = 1436.3 - 27.5 * t5 - 61.04 * t12
                hf_mon = (3929.918 - 54.863 * t5 - 372.3126 * t12
                          + 1.8589 * t5 * t12 + 0.2438 * t5 ** 2 + 9.3897 * t12 ** 2)
                r["hf_dam"] = round(hf_dam, 1)
                r["hf_mon"] = round(hf_mon, 1)
                r["t5"] = round(t5, 2)
                r["t12"] = round(t12, 2)
                hf = hf_mon
                r["zarc"] = 0 if hf < 75 else (1 if hf < 200 else (2 if hf < 450 else 3))
            if s.pr.notna().sum() >= MINC * dim:
                e = float(s.eto.sum())
                r.update(eto=round(e, 1), wb=round(float(s.pr.sum()) - e, 1))
        out.append(r)
    return out

def gumbel(vals, periods=(2, 5, 10, 20, 50, 100)):
    x = np.array([v for v in vals if v is not None], float)
    if len(x) < 8: return []
    rng = np.random.default_rng(42)
    def fit(a):
        b = a.std(ddof=1) * math.sqrt(6) / math.pi
        return a.mean() - 0.5772156649 * b, b
    mu, b = fit(x); boots = [fit(rng.choice(x, len(x))) for _ in range(500)]
    out = []
    for T in periods:
        y = -math.log(-math.log(1 - 1 / T)); bs = [m + bb * y for m, bb in boots]
        out.append({"T": T, "rl": mu + b * y, "lo": float(np.percentile(bs, 2.5)), "hi": float(np.percentile(bs, 97.5))})
    return out

def completeness(df):
    ys = list(range(int(df.year.min()), int(df.year.max()) + 1))
    mat, miss = [], []
    for y in ys:
        row = []
        for m in range(1, 13):
            if pd.Timestamp(y, m, 1) > df.index.max(): row.append(None); continue
            s = df[(df.year == y) & (df.month == m)]
            dim = calendar.monthrange(y, m)[1]
            p = round(100 * (min(s.pr.notna().sum(), s.tx.notna().sum()) if y >= 1998 else s.tx.notna().sum()) / dim) if len(s) else 0
            row.append(p)
            if p < 80: miss.append(f"{y}-{m:02d}")
        mat.append(row)
    return {"years": ys, "matrix": mat, "missing": miss}

def get_oni(f_oni, max_m):
    f = Path(f_oni) if f_oni else D / "oni.csv"
    if not f.exists() or os.environ.get("REFRESH_ONI"):
        try:
            r = requests.get("https://psl.noaa.gov/data/correlation/oni.data", timeout=30)
            r.raise_for_status()
            rows = []
            for ln in r.text.splitlines():
                p = ln.split()
                if len(p) == 13 and p[0].isdigit() and 1900 < int(p[0]) < 2100:
                    for i, v in enumerate(p[1:], 1):
                        x = float(v)
                        if -4 <= x <= 4: rows.append((f"{p[0]}-{i:02d}", x))
            if len(rows) > 500:
                pd.DataFrame(rows, columns=["m", "oni"]).to_csv(f, index=False)
        except Exception as e:
            print("ONI offline:", e)
    if f.exists():
        try:
            o = pd.read_csv(f)
            cm = "m" if "m" in o.columns else o.columns[0]
            cv = "oni" if "oni" in o.columns else o.columns[1]
            o[cm] = o[cm].astype(str).str[:7]
            o[cv] = pd.to_numeric(o[cv], errors="coerce")
            o = o.dropna()
            o = o[(o[cv] >= -4) & (o[cv] <= 4)]
            if max_m: o = o[o[cm] <= max_m]
            return {r[cm]: float(r[cv]) for _, r in o.iterrows()}
        except Exception: return {}
    return {}

def logos():
    out = {}
    base = Path("assets/logos")
    exts = [("png", "image/png"), ("svg", "image/svg+xml"), ("jpg", "image/jpeg"),
            ("jpeg", "image/jpeg"), ("webp", "image/webp")]
    def load(cands):
        for c in cands:
            for ext, mime in exts:
                pth = base / f"{c}.{ext}"
                if pth.exists():
                    return f"data:{mime};base64," + base64.b64encode(pth.read_bytes()).decode()
        return None
    for n in ("cepagri", "unicamp", "embrapa"):
        reg = load([f"logo_{n}", f"{n}"])
        if reg:
            out[n] = reg
        if n == "cepagri":
            cands = [f"logo_{n}_fundo_transparente", f"logo_{n}_fundo_black",
                     f"{n}_fundo_transparente", f"{n}_fundo_black"]
        else:
            cands = [f"logo_{n}_fundo_black", f"logo_{n}_fundo_transparente",
                     f"{n}_fundo_black", f"{n}_fundo_transparente"]
        dark = load(cands)
        if dark:
            out[f"{n}_dark"] = dark
    return out

def clean(o):
    if isinstance(o, dict): return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if (o != o or o in (float("inf"), float("-inf"))) else round(float(o), 3)
    if isinstance(o, np.integer): return int(o)
    if isinstance(o, np.bool_): return bool(o)
    return o

def build_station(st):
    base_t = tuple(st.get("base_t", [1971, 2000]))
    base_p = tuple(st.get("base_p", [1998, 2020]))
    lat = float(st.get("lat", -31.87))
    df = load_daily(st["diario"], st.get("resumo"), st.get("pre_xlsx"), base_t, base_p, lat, st.get("temp_switch"))
    res_m, norm, qcl = load_resumo(st.get("resumo"))
    th = {"tx90": cal_pct(df, "tx", 90, base_t), "tx10": cal_pct(df, "tx", 10, base_t),
          "tn90": cal_pct(df, "tn", 90, base_t), "tn10": cal_pct(df, "tn", 10, base_t)}
    doy = df.doy.to_numpy()
    df["hot"] = (df.tx.to_numpy() > th["tx90"][doy]).astype(int)
    df["cold"] = (df.tn.to_numpy() < th["tn10"][doy]).astype(int)
    A = annual(df, th, base_p)
    oni = get_oni(st.get("oni", "data/oni.csv"), None)
    m_rows = monthly(df, res_m)
    ag = agro(df)
    xlsx_name = f"serie_historica_{st['id']}.xlsx"
    with pd.ExcelWriter(D / xlsx_name, engine="openpyxl") as w:
        d = df.reset_index()
        cols = [c for c in ["date", "pr", "tx", "tn", "ta", "ur", "rs", "eto"] if c in d.columns]
        d[cols].to_excel(w, sheet_name="Diario", index=False)
        mdf = pd.DataFrame(m_rows)
        if len(mdf) and "m" in mdf.columns:
            mdf.insert(0, "data", mdf["m"] + "-01")
            mdf.insert(1, "ano", mdf["m"].str[:4].astype(int))
            mdf.insert(2, "mes", mdf["m"].str[5:7].astype(int))
        mdf.to_excel(w, sheet_name="Mensal", index=False)
        pd.DataFrame(A).to_excel(w, sheet_name="ETCCDI_Anual", index=False)
        pd.DataFrame(ag).to_excel(w, sheet_name="Agro", index=False)
        if oni:
            pd.DataFrame([{"month": k, "oni": v} for k, v in sorted(oni.items())]).to_excel(w, sheet_name="ONI", index=False)
        nr = []
        for mo, vals in norm.items():
            row = {"month": f"{mo:02d}"}; row.update(vals); nr.append(row)
        pd.DataFrame(nr).to_excel(w, sheet_name="Normais", index=False)
    res = {}
    rf = Path(st["resumo"])
    if rf.exists():
        try:
            r = pd.read_csv(rf)
            if len(r): res = {k: v for k, v in r.iloc[-1].to_dict().items() if pd.notna(v) and v != ""}
        except Exception: pass
    return {
        "switch": df.attrs["switch"], "id": st["id"], "nome": st.get("nome", st["id"]), "titulo": st.get("titulo", st["id"]),
        "coord": st.get("coord", ""), "lat": st.get("lat", -31.87), "lon": st.get("lon", -52.36), "alt": st.get("alt", 0),
        "xlsx": xlsx_name, "M": m_rows, "A": A, "AG": ag,
        "RET": {k: gumbel([a[k] for a in A]) for k in ("Rx1day", "Rx5day")},
        "ONI": oni, "NORM": norm, "QC": qcl, "C": completeness(df), "R": res,
        "gen": date.today().isoformat(), "last": df.index.max().date().isoformat(),
        "hash": hashlib.sha256(Path(st["diario"]).read_bytes()).hexdigest()[:12],
        "base": list(base_t), "baseP": list(base_p), "PRE": "estação antiga (2 m), sem ajuste",
        "SPI": spi_spei(m_rows),
        "PET": {"tmin": pettitt_test([a.get("tnm") for a in ag], [a["year"] for a in ag]),
                "tmax": pettitt_test([a.get("txm") for a in ag], [a["year"] for a in ag])}
    }

# ===== Auto timestamps em TODAS as abas do XLSX =====
def _ensure_ts(df, sheet=""):
    if df is None or len(df) == 0:
        return df
    df = df.copy()
    cols = set(df.columns)
    add = {}
    if "m" in cols:
        m_raw = df["m"]
        m = (m_raw.dt.strftime("%Y-%m")
             if pd.api.types.is_datetime64_any_dtype(m_raw)
             else m_raw.astype(str).str[:7])
        if "ano" not in cols: add["ano"] = pd.to_numeric(m.str[:4], errors="coerce").astype("Int64")
        if "mes" not in cols: add["mes"] = pd.to_numeric(m.str[5:7], errors="coerce").astype("Int64")
        if "data" not in cols: add["data"] = m + "-01"
    elif "date" in cols:
        d = pd.to_datetime(df["date"], errors="coerce")
        if "ano" not in cols: add["ano"] = d.dt.year.astype("Int64")
        if "mes" not in cols: add["mes"] = d.dt.month.astype("Int64")
    elif "year" in cols:
        y = pd.to_numeric(df["year"], errors="coerce").astype("Int64")
        if "ano" not in cols: add["ano"] = y
        if "data" not in cols: add["data"] = y.astype(str) + "-01-01"
    elif "mo" in cols:
        mo = pd.to_numeric(df["mo"], errors="coerce").astype("Int64")
        if "mes" not in cols: add["mes"] = mo
        if "mes_nome" not in cols:
            nomes = {1:"jan",2:"fev",3:"mar",4:"abr",5:"mai",6:"jun",
                     7:"jul",8:"ago",9:"set",10:"out",11:"nov",12:"dez"}
            add["mes_nome"] = mo.map(nomes)
    for k, v in add.items():
        df[k] = v
    order = [c for c in ["data","date","ano","mes","mes_nome"] if c in df.columns]
    rest = [c for c in df.columns if c not in order]
    return df[order + rest]

_pd_to_excel_orig = pd.DataFrame.to_excel
def _to_excel_ts(self, writer, sheet_name="Sheet1", **kw):
    return _pd_to_excel_orig(self.pipe(_ensure_ts), writer, sheet_name=sheet_name, **kw)
pd.DataFrame.to_excel = _to_excel_ts
# ===== fim =====
