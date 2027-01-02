"""Complete the attested name lists in a private copy of the installed help."""

from collections import Counter, defaultdict
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import sys

# These names are supplied by the analyzer's own overlays, even for older archives.
OVERLAYS = {("ClientApplicationForm", "methods"): ("GetConversationAsync",),
            ("ClientApplicationForm", "properties"): ("WindowOpeningMode", "FormWindowOpeningMode")}


def key(name):
    return unescape(name).casefold()


def owners(types):
    # As in the analyzer, an ambiguous exact name cannot fall back to a prefix.
    counts = Counter(key(item["english_name"]) for item in types)
    full, heads = {}, {}
    for item in types:
        canonical = item["english_name"]
        unique = canonical if counts[key(canonical)] == 1 else None
        prefixes = set()
        for folded in {key(item["name"]), key(canonical)} - {""}:
            full[folded] = None if folded in full else unique
            head, dot, _ = folded.partition(".")
            if dot and head:
                prefixes.add(head)
        for head in prefixes:
            heads[head] = None if head in heads else unique
    return heads | full


def surface_hash(sections):
    # Count duplicates and distinguish a method from a property of the same name.
    names = [section + ":" + name.casefold() for section, items in sections.items() for name in items]
    return sha256("\n".join(sorted(names)).encode()).hexdigest()


def candidates(actual, additions):
    names = {item[field].casefold() for item in actual for field in ("name", "english_name")}
    aliases = {item["name"].casefold(): item for item in actual}
    for member in additions:
        if member["english_name"].casefold() not in names:
            # Keep the installed description and signature under BOTH English names.
            original = aliases.get(member["name"].casefold())
            yield dict(original, english_name=member["english_name"]) if original else member


def section_names(records, overlays):
    names = []
    aliases = Counter()
    for item in records:
        names.append((item["english_name"] or item["name"]).casefold())
        aliases.update({item["name"].casefold(), item["english_name"].casefold()})
    for overlay in overlays:
        if not aliases[overlay.casefold()]:
            names.append(overlay.casefold())
    # A second record with the same spelling in either language makes the
    # analyzer's lookup ambiguous, even if the English list alone looks right.
    if any(aliases[name] > 1 for name in names):
        return None
    return names


def complete(data, expected):
    types = owners(data["types"])
    if not types:
        raise ValueError
    have = defaultdict(list)
    last = {"methods": 0, "properties": 0}
    for section in last:
        for item in data[section]:
            last[section] = max(last[section], item["id"])
            have[key(item["type_name"]), section].append(item)

    incomplete = set(expected)
    changed = False
    for name, spec in expected.items():
        canonical = types.get(key(name))
        if not canonical:
            continue
        additions, surface = {}, {}
        for section in last:
            actual = have[key(canonical), section]
            additions[section] = list(candidates(actual, spec.get(section, ())))
            surface[section] = section_names(actual + additions[section], OVERLAYS.get((name, section), ()))
        # Leave the whole type alone on an unknown gap, duplicate or extra member.
        if None in surface.values() or surface_hash(surface) != spec["sha256"]:
            continue
        incomplete.remove(name)
        # The analyzer needs even newer members for exact matching. On older
        # platforms it will not report use of those unavailable members.
        for section, items in additions.items():
            for item in items:
                last[section] += 1
                data[section].append(dict(item, id=last[section], type_name=canonical))
                changed = True
    return changed, sorted(incomplete)


def rewrite(source, destination, digest):
    raw = source.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError
    data = json.loads(raw)
    expected = json.loads(Path(__file__).with_suffix(".json").read_bytes())
    changed, incomplete = complete(data, expected)
    if changed:
        del raw
        with destination.open("w", encoding="utf8") as stream:
            json.dump(data, stream, ensure_ascii=False, separators=(",", ":"))
    else:
        destination.write_bytes(raw)
    destination.with_name("incomplete.json").write_text(json.dumps(incomplete), encoding="ascii")


if __name__ == "__main__":
    rewrite(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
