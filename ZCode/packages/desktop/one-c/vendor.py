"""Prepare pinned offline browser dependencies. Run once from the project root."""
import base64, hashlib, io, tarfile, urllib.request, shutil, sys, zipfile
from pathlib import Path

dest = Path('web/vendor')
packages = {
 'monaco-editor': ('0.52.2','GEQWEZmfkOGLdd3XK8ryrfWz3AIP8YymVXiPHEdewrUq7mh0qrKrfHLNCXcbB6sTnMLnOZ3ztSiKcciFUkIJwQ==','min/vs/'),
 'vscode-oniguruma': ('2.0.1','poJU8iHIWnC3vgphJnrLZyI3YdqRlR27xzqDmpPXYzA93R4Gk8z7T6oqDzDoHjoikA2aS82crdXFkjELCdJsjQ==','release/'),
 'vscode-textmate': ('9.2.0','rkvG4SraZQaPSN/5XjwKswdU0OP9MF28QjrYzUBbhb8QyG3ljB1Ky996m++jiI7KdiAP2CkBiQZd9pqEDTClqA==','release/'),
 'lucide-static': ('0.468.0','JvpWui2umxRyEVMoETfMzb+qKqibV/sdoqJbKmW1JLdkuhXluJKoO6NqCbvCK/vAbUuH5bTEFD4T6uECsrNcnA==','sprite.svg'),
}
for name,(version,checksum,prefix) in packages.items():
    print(name,flush=True)
    url=f'https://registry.npmjs.org/{name}/-/{name}-{version}.tgz'
    data=urllib.request.urlopen(url,timeout=60).read()
    if hashlib.sha512(data).digest()!=base64.b64decode(checksum):
        raise ValueError(name)
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as tar:
        for file in tar:
            rel=file.name.removeprefix('package/')
            if file.isfile() and (rel.startswith(prefix) or rel.upper().startswith(('LICENSE','NOTICE','THIRDPARTY'))):
                path=dest/name/rel
                if not path.resolve().is_relative_to((dest/name).resolve()):
                    raise ValueError(rel)
                path.parent.mkdir(exist_ok=True,parents=True)
                path.write_bytes(tar.extractfile(file).read())
files = ["syntaxes/1c.tmLanguage.json", "syntaxes/1c-query.tmLanguage.json", "LICENSE.md"]
if "--download-grammar" in sys.argv:
    url = "https://github.com/1c-syntax/vsc-language-1c-bsl/releases/download/v2.1.4/language-1c-bsl-2.1.4.vsix"
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != "9bae8e6b3f1ff65fecab0ecd87d340424ec3b4f53de47c1172cb10d9a1ff39f9":
        raise ValueError("Unexpected language-1c-bsl package")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        for name in files:
            (dest / Path(name).name).write_bytes(package.read("extension/" + name))
else:
    ext = Path.home() / ".vscode/extensions/1c-syntax.language-1c-bsl-2.1.4"
    for name in files:
        shutil.copy(ext / name, dest / Path(name).name)
