import json
from pathlib import Path

REQUIRED = ("id", "nome", "lat", "lon", "diario")
FILES = ("diario", "resumo", "pre_xlsx", "oni")


def load_stations(root="stations"):
    out = []
    for f in sorted(Path(root).glob("*/station.json")):
        st = json.loads(f.read_text(encoding="utf-8"))
        missing = [k for k in REQUIRED if k not in st]
        if missing or st["id"] != f.parent.name:
            raise ValueError(f"{f}: faltam {missing} ou id difere da pasta")
        for k in FILES:
            if st.get(k):
                st[k] = str(f.parent / st[k])
        st["folder"] = str(f.parent)
        out.append(st)
    if not out:
        raise ValueError("nenhuma estação encontrada")
    return out
