from agromet.config import load_stations


def test_stations_are_valid():
    ids = [s["id"] for s in load_stations()]
    assert "pelotas" in ids and len(ids) == len(set(ids))
