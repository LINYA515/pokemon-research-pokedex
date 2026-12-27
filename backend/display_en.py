"""Use the local PokéAPI snapshot for display only, leaving retrieval records intact."""

import csv
import re
from functools import lru_cache
from pathlib import Path


def _english_rows(directory, filename, key, version=None):
    """Pick the latest nonempty English flavor text, independent of CSV order."""
    rows = {}
    try:
        with (directory / filename).open(encoding="utf-8-sig", newline="") as source:
            for row in csv.DictReader(source):
                if row.get("local_language_id", row.get("language_id")) != "9":
                    continue
                entity = int(row.get(key) or "")
                if version:
                    if not (row.get("flavor_text") or "").strip():
                        continue
                    current = int(row.get(version) or "")
                    if entity in rows and current <= int(rows[entity][version]):
                        continue
                rows[entity] = row
    except (OSError, csv.Error, ValueError):
        # Some deployments ship only the SQLite database, without source CSVs.
        return {}
    return rows


@lru_cache(maxsize=1)
def _load(data_dir: Path, commit: str):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        return {}, {}, {}, {}, {}
    directory = data_dir / "raw" / commit
    names = _english_rows(directory, "pokemon_species_names.csv", "pokemon_species_id")
    versions = _english_rows(directory, "version_names.csv", "version_id")
    descriptions = _english_rows(directory, "pokemon_species_flavor_text.csv", "species_id", "version_id")
    abilities = _english_rows(directory, "ability_names.csv", "ability_id")
    effects = _english_rows(directory, "ability_flavor_text.csv", "ability_id", "version_group_id")
    return names, versions, descriptions, abilities, effects


def with_english_details(engine, detail):
    names, versions, descriptions, abilities, effects = _load(
        engine.db_path.parent, str(engine.metadata.get("commit", ""))
    )

    def labels(row):
        return {"display_en": row["name"]} if row.get("name") else {}

    species_id = detail["id"]
    species = names.get(species_id, {})
    result = {**detail, **labels(species)}
    if species.get("genus"):
        result["genus_en"] = species["genus"]
    if description := descriptions.get(species_id):
        result["description_en"] = " ".join(description["flavor_text"].split())
        version = versions.get(int(description["version_id"]), {})
        if version.get("name"):
            result["description_version_en"] = version["name"]
    result["evolution"] = [
        {**p, "name_en": engine.by_id[p["id"]]["name_en"], **labels(names.get(p["id"], {}))}
        for p in detail["evolution"]
    ]
    result["abilities"] = []
    for ability in detail["abilities"]:
        item = {**ability, **labels(abilities.get(ability["id"], {}))}
        if effect := effects.get(ability["id"]):
            item["effect_en"] = " ".join(effect["flavor_text"].split())
        result["abilities"].append(item)
    return result
