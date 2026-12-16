import json, os, sys
from pathlib import Path
from . import analysis, extract
from .config import FILES, load_stations


def update(stations):
    for st in stations:
        src = st.get("source", {})
        if src.get("type") != "embrapa_pdf":
            continue
        extract.use(Path(st["diario"]).parent, src["url_env"])
        if not extract.base_url():
            raise SystemExit(f"{st['id']}: defina {src['url_env']}")
        sys.argv = ["extract"]
        extract.main()
    os.environ["REFRESH_ONI"] = "1"


def build(stations, out=Path("site")):
    out.mkdir(exist_ok=True)
    analysis.D = out
    data = {}
    for st in stations:
        lost = [st[k] for k in FILES if st.get(k) and k != "oni" and not Path(st[k]).exists()]
        if lost:
            raise SystemExit(f"{st['id']}: arquivos ausentes {lost}")
        data[st["id"]] = analysis.build_station(st)
    payload = {"ST_ID": next(iter(data)), "STATIONS": data, "META": analysis.META, "LOGOS": analysis.logos()}
    js = json.dumps(analysis.clean(payload), ensure_ascii=False).replace("</", "<\\/")
    html = Path(__file__).with_name("template.html").read_text(encoding="utf-8")
    (out / "index.html").write_text(html.replace("__DATA__", js), encoding="utf-8")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    stations = load_stations()
    if cmd == "update":
        update(stations)
    build(stations)


if __name__ == "__main__":
    main()
