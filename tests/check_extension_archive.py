"""Check the archives passed to 1C without opening a database."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile

from check_forms import descriptor, name, write
from incremental import FullPlan, PartialPlan, VersionIndex, zip_steps
from metadata import xml
from sources import inventory


def hashes(root):
    return {rel: sha256((root / rel).read_bytes()).hexdigest() for rel in inventory(root)}


def check(tmp, common, standalone):
    root = tmp / name()
    extension, owner, form, first, second = (name() for _ in range(5))
    prefix = f"CommonForms/{form}" if common else f"Catalogs/{owner}/Forms/{form}"
    key = f"CommonForm.{form}" if common else f"Catalog.{owner}.Form.{form}"
    layout = prefix + "/Ext/Form.xml"
    module = prefix + "/Ext/Form/Module.bsl"
    desc = prefix + ".xml"
    write(root, "Configuration.xml", descriptor("Configuration", extension))
    write(root, desc, descriptor("CommonForm" if common else "Form", form,
                                properties="<ObjectBelonging>Adopted</ObjectBelonging>"))
    write(root, module, "// " + name())
    pictures = {f"{prefix}/Ext/Form/Items/{button}/Picture.png" for button in (first, second)}

    def controls(button):
        return (f'<ChildItems><Button name="{button}" id="1"><Picture><xr:Abs>Picture.png</xr:Abs>'
                '</Picture></Button></ChildItems>')

    write(root, layout, f'<Form xmlns:xr="xr">{controls(first)}<BaseForm>{controls(second)}</BaseForm></Form>')
    uid = xml(root / desc)[0].get("uuid")
    index = VersionIndex(f"""<ConfigDumpInfo><ConfigVersions>
        <Metadata name="{key}" id="{uid}" configVersion="v1"/>
        <Metadata name="{key}.Form" id="{uuid4()}" configVersion="v2"/>
        </ConfigVersions></ConfigDumpInfo>""")
    full = FullPlan("test")

    def build(plan, current, *, target=extension, fail=False):
        archive = tmp / (name() + ".zip")
        before = hashes(root)
        try:
            steps = zip_steps(root, target, extension, plan, current, standalone, archive, Mock())
        except ValueError as error:
            message = str(error)
            assert fail and form in message and "Добавить в расширение" in message, message
            assert all(button in message for button in (first, second)), message
            assert not archive.exists()
        else:
            assert not fail, "Incomplete form was sent for import"
            partial = isinstance(plan, PartialPlan)
            assert len(steps) == 2
            assert (("--partial" if standalone else "-partial") in steps[0][1]) == partial
            if partial:
                listing = (steps[0][1] if standalone else archive.with_suffix(".txt").read_text("utf-8-sig").splitlines())
                assert layout in listing and pictures.isdisjoint(listing)
            with ZipFile(archive) as packed:
                selected = set(plan.files) | pictures if partial else set(current)
                assert set(packed.namelist()) == selected
                assert all(sha256(packed.read(rel)).hexdigest() == current[rel] for rel in selected)
        assert hashes(root) == before

    missing = hashes(root)
    build(full, missing, fail=True)
    build(index.plan(root, {**missing, layout: "previous"}, missing), missing, fail=True)
    with patch("incremental.picture_paths") as scan:
        build(full, missing, target="")
        scan.assert_not_called()
    # A stale snapshot must not mask recently deleted files.
    build(full, {**missing, **dict.fromkeys(pictures, "previous")}, fail=True)
    for rel in pictures:
        write(root, rel, name())
    # File exists now, but the supplied snapshot still lacks the resource.
    build(full, missing, fail=True)
    current = hashes(root)
    build(full, current)
    # A new owner can put all its children in the initial incremental selection.
    build(PartialPlan(sorted(current), set(), {}), current)
    # A form without BaseForm is outside the borrowed resource check.
    write(root, f"CommonForms/{name()}/Ext/Form.xml", f'<Form xmlns:xr="xr">{controls(first)}</Form>')
    build(full, hashes(root))
    # An unrelated broken form is outside the partial import.
    write(root, f"CommonForms/{name()}/Ext/Form.xml", "<Form><BaseForm>")
    current = hashes(root)
    for changed in (layout, desc, module):
        plan = index.plan(root, {**current, changed: "previous"}, current)
        assert isinstance(plan, PartialPlan) and set(plan.files) == {desc, layout, module}
        build(plan, current)


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        for common in (True, False):
            for standalone in (True, False):
                check(Path(directory).resolve(), common, standalone)
    print("Borrowed form ZIP checks passed")
