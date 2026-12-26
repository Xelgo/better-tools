"""Explicit Git checkout for discovery. Never update an existing worktree."""

from language import tr
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from git_command import git_command
from storage import temp_parent


def repository_address(value):
    if isinstance(value, str) and value.isprintable() and value and not value.startswith("-"):
        local = Path(value)
        if local.is_absolute() and local.is_dir():
            return str(local.resolve()), "file"
        if re.fullmatch(r"[\w.]+@[\w.][\w.-]*:[^:\s][^\s]*", value):
            return value, "ssh"
        url = urlsplit(value)
        if (url.scheme in ("https", "ssh") and url.hostname and not url.hostname.startswith("-")
                and url.path and not url.query and not url.fragment and "\\" not in value
                and url.password is None and (url.username is None or
                    (url.scheme == "ssh" and re.fullmatch(r"[\w.][\w.-]*", url.username)))
                and not any(c.isspace() for c in value)):
            return value, url.scheme
    raise ValueError(tr("Укажите HTTPS- или SSH-адрес без пароля и токена либо полный путь к репозиторию."))


def clone(parent, repository, folder):
    source, protocol = repository_address(repository)
    if (not isinstance(folder, str) or not folder or not folder.isprintable()
            or folder.rstrip(". ") != folder or re.search(r'[<>:"/\\|?*]', folder)
            or folder.casefold() == ".git"):
        raise ValueError(tr("Укажите имя новой подпапки без пути."))
    target = parent / folder
    if protocol == "file" and target.is_relative_to(Path(source)):
        raise ValueError(tr("Выберите папку вне исходного репозитория."))
    args, env = git_command(parent, ["clone", "--quiet", "--no-local", "--no-recurse-submodules", "--template=",
                                     "--", source, str(target)], protocol=protocol)
    try:
        target.mkdir()
    except FileExistsError:
        raise ValueError(tr("Папка уже существует. Выберите другое имя или используйте «Найти в папке».")) from None

    try:
        result = subprocess.run(
            args, cwd=parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=900,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(tr("Git не завершил клонирование за 15 минут. Проверьте соединение и папку назначения.")) from None
    if result.returncode:
        # Only remove an empty directory created by this attempt. Never echo Git credentials.
        try:
            target.rmdir()
        except OSError:
            pass
        raise ValueError(tr("Не удалось клонировать репозиторий. Проверьте адрес, доступ Git и место на диске."))
    return target


def git_read(root, *args, output=None, request=None):
    try:
        command, env = git_command(root, args)
        result = subprocess.run(
            command, cwd=root, stdout=output or subprocess.PIPE,
            input=request, stdin=subprocess.DEVNULL if request is None else None, stderr=subprocess.DEVNULL, timeout=300,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(tr("Не удалось запустить Git или превышено время ожидания")) from None
    if result.returncode:
        raise ValueError(tr("Проверьте локальный репозиторий и выбранный коммит"))
    return result.stdout


def history(root):
    log = git_read(root, "log", "--no-show-signature", "-100", "--format=%H%x09%as%x09%s", "--", ".")
    return [line.split("\t", 2) for line in log.decode("utf8", "replace").splitlines() if line]


def export_commit(root, ref, destination):
    import tempfile
    from metadata_merge import accepted

    if not isinstance(ref, str) or not re.fullmatch("[a-fA-F0-9]{4,64}", ref):
        raise ValueError(tr("Укажите хеш коммита"))
    commit = git_read(root, "rev-parse", "--verify", ref+"^{commit}").decode().strip()
    # Read raw objects. 'git archive' may drop files marked export-ignore or alter module text.
    files = []
    for row in git_read(root,"ls-tree","-rz",commit,"--",".").split(b"\0"):
        if not row:
            continue
        meta, name = row.split(b"\t",1)
        rel = name.decode("utf8")
        if not accepted(rel):
            continue
        mode, kind, sha = meta.split()
        if kind != b"blob" or mode not in (b"100644",b"100755"):
            raise ValueError(tr("В коммите есть ссылка в метаданных"))
        files.append((rel,sha))
    with tempfile.TemporaryFile(dir=temp_parent()) as blobs:
        git_read(root,"cat-file","--batch",output=blobs,request=b"".join(sha+b"\n" for _,sha in files))
        blobs.seek(0)
        for rel,sha in files:
            oid,kind,size = blobs.readline().split()
            if oid!=sha or kind!=b"blob":
                raise ValueError(tr("Не удалось прочитать файл из Git"))
            path = destination/rel
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as out:
                remaining=int(size)
                while remaining:
                    chunk = blobs.read(min(remaining,1024*1024))
                    if not chunk:
                        raise ValueError(tr("Неполный объект Git"))
                    out.write(chunk)
                    remaining-=len(chunk)
            if blobs.read(1)!=b"\n":
                raise ValueError(tr("Неверная граница объекта Git"))
    return commit
