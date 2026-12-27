from copy import deepcopy
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from backend import main


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    commit = "a" * 40
    detail = {
        "id": 1, "name": "一号", "name_en": "first", "genus": "测试类",
        "description": "原始描述", "description_version": "旧版",
        "evolution": [{"id": 1, "name": "一号"}, {"id": 2, "name": "二号"}],
        "abilities": [{"id": 3, "name": "疾行", "name_en": "fast-run", "effect": "加速"}],
    }
    engine = SimpleNamespace(
        db_path=tmp_path / "pokedex.sqlite", metadata={"commit": commit},
        by_id={1: {"name_en": "first"}, 2: {"name_en": "second"}},
        detail=lambda _: detail,
    )
    monkeypatch.setattr(main, "get_engine", lambda: engine)
    return tmp_path / "raw" / commit, detail


def test_english_details_use_same_snapshot_and_keep_originals(snapshot):
    directory, detail = snapshot
    original = deepcopy(detail)
    directory.mkdir(parents=True)
    for file, data in {
        "pokemon_species_names": "pokemon_species_id,local_language_id,name,genus\n1,9,First,Seed\n2,9,Second,Bloom\n1,12,一号,测试类",
        "pokemon_species_flavor_text": 'species_id,version_id,language_id,flavor_text\n1,12,9,"New\nentry."\n1,9,9,Old\n1,13,9,\n1,14,12,中文',
        "version_names": "version_id,local_language_id,name\n12,9,New version\n12,12,新版",
        "ability_names": "ability_id,local_language_id,name\n3,9,Fast Run",
        "ability_flavor_text": "ability_id,version_group_id,language_id,flavor_text\n3,2,9,Boosts speed.\n3,1,9,Older entry",
    }.items():
        (directory / f"{file}.csv").write_text(data, encoding="utf-8")
    result = TestClient(main.app).get("/api/pokemon/1").json()
    assert result["display_en"] == "First" and result["genus_en"] == "Seed"
    assert result["description_en"] == "New entry."
    assert result["description_version_en"] == "New version"
    assert result["evolution"][1] == {**original["evolution"][1], "name_en": "second", "display_en": "Second"}
    assert result["abilities"][0] == {
        **original["abilities"][0], "display_en": "Fast Run", "effect_en": "Boosts speed."
    }
    assert result["description"] == original["description"] and detail == original


def test_missing_csv_files_keep_existing_database_usable(snapshot):
    directory, detail = snapshot
    other = directory.parent / ("b" * 40)
    other.mkdir(parents=True)
    (other / "pokemon_species_names.csv").write_text(
        "pokemon_species_id,local_language_id,name,genus\n1,9,Wrong,Wrong", encoding="utf-8"
    )
    result = TestClient(main.app).get("/api/pokemon/1").json()
    assert result["evolution"][1]["name_en"] == "second"
    assert result["abilities"] == detail["abilities"]
    assert result["genus"] == detail["genus"]
    assert "genus_en" not in result and "description_en" not in result
