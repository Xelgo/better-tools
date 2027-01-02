"""Complete the attested name lists in a private copy of the installed help."""

from collections import defaultdict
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
    # Full names win over the prefix of a parameterized type, in either language.
    full, heads = {}, {}
    for item in types:
        canonical = item["english_name"] or item["name"]
        for name in (item["name"], item["english_name"]):
            if name:
                folded = key(name)
                full.setdefault(folded, canonical)
                if "." in folded:
                    heads.setdefault(folded.partition(".")[0], canonical)
    return heads | full


def complete(data, expected):
    types = owners(data["types"])
    if not types:
        raise ValueError
    changed = False
    incomplete = set()
    for section in ("methods", "properties"):
        records = data[section]
        have = defaultdict(list)
        last = 0
        for item in records:
            last = max(last, item["id"])
            have[key(item["type_name"])].append(item)
        for name, members in expected.items():
            canonical = types.get(key(name))
            if not canonical:
                incomplete.add(name)
                continue
            actual = have[key(canonical)]
            names = defaultdict(set)
            for index, item in enumerate(actual):
                for field in ("name", "english_name"):
                    names[item[field].casefold()].add(index)
            matched = set()
            for english in OVERLAYS.get((name, section), ()):
                matched.update(names.get(english.casefold(), ()))
            for russian, english in members[section]:
                # Two English names can share a Russian spelling. The attestation
                # resolves each English name separately, so keep both records.
                hits = names.get(english.casefold())
                if not hits:
                    last += 1
                    records.append(dict(id=last, type_name=canonical, name=russian, english_name=english))
                    changed = True
                elif len(hits) != 1 or matched.intersection(hits):
                    incomplete.add(name)
                else:
                    matched.update(hits)
            # Never drop an extra installed name to make the lists match.
            if len(matched) != len(actual):
                incomplete.add(name)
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
