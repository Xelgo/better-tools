import ctypes
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from PIL import ImageGrab

win = os.name == "nt"
exe = Path(os.environ["RUNNER_TEMP"]) / "shots/debug" / ("bt-starter.exe" if win else "bt-starter")
out = Path("pictures")
out.mkdir()


def origin():
    if not win:
        return 0, 0
    user = ctypes.windll.user32
    user.SetProcessDPIAware()
    window = user.FindWindowW(None, "Рабочие области · better tools")
    point = (ctypes.c_long * 2)()
    assert window and user.ClientToScreen(window, point)
    return tuple(point)


for scale in ([1] if win else [1, 2]):
    base = Path(tempfile.mkdtemp()).resolve()
    home = base / "one-c"
    home.mkdir()
    area = base / "Демо"
    area.mkdir()
    (home / "launcher.json").write_text(json.dumps([dict(path=str(area), name="Демо", ideVersion="")]))
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(base), GDK_SCALE=str(scale))
    with subprocess.Popen([exe], env=env) as process:
        try:
            start = time.monotonic()
            previous = ""
            while True:
                time.sleep(.1)
                assert time.monotonic() - start < 100
                if not (home / "shot").is_file():
                    continue
                data = (home / "shot").read_text("utf8")
                if not data or data == previous:
                    continue
                previous = data
                name, width, height, ratio = json.loads(data)
                print(name, width, height, ratio, flush=True)
                if name == "done":
                    break
                x, y = origin()
                picture = ImageGrab.grab((x, y, x + round(width * ratio), y + round(height * ratio)))
                assert picture.convert("L").getextrema()[1] - picture.convert("L").getextrema()[0] > 50
                picture.save(out / f"{scale}-{name}.png")
        finally:
            process.terminate()
