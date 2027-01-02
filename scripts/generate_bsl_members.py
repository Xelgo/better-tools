"""Usage: python scripts/generate_bsl_members.py PATH_TO_BSL_ANALYZER_CHECKOUT"""
import argparse
import json
from pathlib import Path
import sys

IDE = Path(__file__).resolve().parents[1] / "ide/packages/desktop/one-c"
sys.path.insert(0, str(IDE))
from bsl_members import key, owners, surface_hash


# Union of gaps observed with 8.3.27.2214, 8.5.1.1592/1664 and 8.5.4.2145.
# Review this selection when updating the analyzer. Never ship the help itself.
GAPS = {
    "ОбработкаОбъект": {"AttributeName", "TabularSectionName"},
    "ExternalDataProcessor": {"AttributeName", "TabularSectionName"},
    "ExternalReport": {"AttributeName", "TabularSectionName"},
    "СправочникМенеджер": {"GetPredefinedItemName", "NameOfAPredefinedCatalogItem"},
    "РегистрНакопленияМенеджер": {"GetTotalsPeriod"},
    "РегистрБухгалтерииМенеджер": {"GetMaxTotalsPeriod"},
    "ПланВидовХарактеристикМенеджер": {"GetPredefinedItemName", "PredefinedCharacteristicTypeName"},
    "ПланСчетовМенеджер": {"GetPredefinedItemName", "PredefinedAccountName"},
    "ПланВидовРасчетаМенеджер": {"GetPredefinedItemName", "TheNameOfAPredefinedObject"},
    "ПеречислениеМенеджер": {"EnumValueName"},
    "КонстантаМенеджерЗначения": {"CommonAttributeName"},
    "ClientApplicationForm": {"AttributeName", "OnCloseNotifyDescription", "ChildItemsTitleLocation",
                              "CreateButtonsGroupPicture", "CreateButtonsGroupTitle", "OnWindowOpenLockMode",
                              "ScaleVariant", "ShowCommandBar", "WindowViewMode"},
    "Client application form extension for reports": {"GetToolTip"},
}


def generate(overlays, facts):
    types = owners(facts["types"])
    table = {}
    for attestation in overlays["type_member_surface_attestations"]:
        if not (members := attestation.get("members")):
            continue
        owner = attestation["type"]
        if attestation["verified_against_version"] != "8.3.27":
            raise ValueError(f"Review minimum help version for {owner}")
        spec = table[owner] = dict(sha256=surface_hash(members))
        for section in ("methods", "properties"):
            for name in members.get(section, ()):
                if name not in GAPS.get(owner, ()):
                    continue
                item, = (row for row in facts[section] if row["type_name"] == types[key(owner)]
                         and row["english_name"] == name)
                record = dict(name=item["name"], english_name=name)
                if section == "methods":
                    record["parameters"] = [dict(name=p["name"], is_optional=p["is_optional"])
                                            for p in item["parameters"]]
                spec.setdefault(section, []).append(record)
    for owner, selected in GAPS.items():
        if selected != {r["english_name"] for s in ("methods", "properties") for r in table[owner].get(s, ())}:
            raise ValueError(f"Review missing members for {owner}")
    return table


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    folder = parser.parse_args().checkout / "crates/bsl-platform/data"
    result = generate(json.loads((folder / "platform_overlays.json").read_bytes()),
                      json.loads((folder / "platform_facts.json").read_bytes()))
    (IDE / "bsl_members.json").write_bytes((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode())
