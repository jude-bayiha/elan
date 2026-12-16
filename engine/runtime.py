"""Assemble an isolated Linux runtime from the user's existing Firefox installation."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import struct
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
MODULE = ROOT / "firefox/ElanEngine.sys.mjs"
POLICY = ROOT.parent / "firefox/policy.js"
LIBRARY = ROOT / "target/release/libelan_engine.so"
COMPONENT = "modules/ElanEngine.sys.mjs"
MARKER = ".elan-runtime"
STARTUP = b'case "final-ui-startup":'
HOOK = b'''
        try {
          ChromeUtils.importESModule("resource://gre/modules/ElanEngine.sys.mjs").start();
        } catch (error) {
          console.error("Elan Engine could not start", error);
        }'''


@contextmanager
def read_jar(path):
    """Read both regular ZIPs and Mozilla jars with a front-loaded directory."""
    data = path.read_bytes()
    if data[4:8] == b"PK\x01\x02":
        # Mozilla's optimized layout repeats the end record, but the directory
        # still lives at byte 4. Supply zipfile with a conventional view.
        if len(data) < 30 or data[-22:-18] != b"PK\x05\x06":
            raise BadZipFile("Missing optimized JAR footer")
        size, offset, comment = struct.unpack_from("<IIH", data, len(data) - 10)
        if offset != 4 or comment or size > len(data) - 26:
            raise BadZipFile("Unsupported optimized JAR directory")
        data += data[4:4 + size] + data[-22:-6] + struct.pack("<I", len(data)) + b"\0\0"
    with ZipFile(BytesIO(data)) as archive:
        yield archive


def components(module):
    yield module
    for file in sorted(module.parent.glob("Elan*.sys.mjs")):
        if file.name != MODULE.name and file != module:
            yield file


def integrate(source, output, module):
    """Only rewrite the copy. Reject an unfamiliar startup layout."""
    with read_jar(source) as src:
        glue = [n for n in src.namelist() if n.endswith("/BrowserGlue.sys.mjs")]
        if len(glue) != 1 or COMPONENT in src.namelist():
            raise ValueError("Unsupported Firefox application archive")
        startup = src.read(glue[0])
        if startup.count(STARTUP) != 1:
            raise ValueError("Unsupported Firefox startup hook")
        startup = startup.replace(STARTUP, STARTUP + HOOK)
        with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=1) as dst:
            for entry in src.infolist():
                dst.writestr(entry.filename, startup if entry.filename == glue[0] else src.read(entry))
            dst.writestr("modules/ElanPolicy.sys.mjs",
                         POLICY.read_bytes() + b"\nexport { ElanPolicy };\n")
            for file in components(module):
                dst.writestr("modules/" + file.name, file.read_bytes())


def find_firefox(explicit=None):
    candidates = [explicit] if explicit else [
        Path("/usr/lib64/firefox"), Path("/usr/lib/firefox"), Path("/opt/firefox")]
    for directory in candidates:
        if all((directory / name).is_file() for name in
               ("firefox", "omni.ja", "application.ini", "libxul.so", "browser/omni.ja")):
            return directory.resolve()
    raise FileNotFoundError("Firefox Linux introuvable. Indique son dossier avec --firefox-dir.")


def fingerprint(source, library, module):
    digest = sha256(str(source).encode())
    for path in (Path(__file__), library, POLICY, *components(module), source / "application.ini"):
        digest.update(path.read_bytes())
    for path in (source / name for name in ("firefox", "omni.ja", "browser/omni.ja", "libxul.so")):
        info = path.stat()
        digest.update(str((info.st_ino, info.st_size, info.st_mtime_ns)).encode())
    return digest.hexdigest()


def prepare(source, cache, library=LIBRARY, module=MODULE):
    """Rebuild on update. The caller holds the per-runtime lock until exit."""
    dest = cache / "runtime"
    if dest.is_symlink() or (dest.exists() and not (dest / MARKER).is_file()):
        raise ValueError("Refusing to replace an unmanaged directory")
    if not library.is_file():
        raise FileNotFoundError("Compile d’abord le moteur avec cargo build --release --locked.")
    key = fingerprint(source, library, module)
    if (dest.is_dir() and (dest / MARKER).read_text() == key and
            all((dest / n).is_file() for n in ("firefox", "libelan_engine.so", "omni.ja"))):
        return dest
    with tempfile.TemporaryDirectory(dir=cache) as stage:
        work = Path(stage) / "runtime"

        def skip(folder, _):
            return {"omni.ja", "libelan_engine.so"} if Path(folder) == source else set()

        shutil.copytree(source, work, symlinks=True, ignore=skip)
        integrate(source / "omni.ja", work / "omni.ja", module)
        shutil.copyfile(library, work / "libelan_engine.so")
        if fingerprint(source, library, module) != key:
            raise RuntimeError("Firefox changed during preparation. Retry after the update.")
        (work / MARKER).write_text(key)
        if dest.exists():
            dest.rename(Path(stage) / "previous")
        work.rename(dest)
    return dest
