"""Source lookups for a run: a listed project's source, or another pull request's whole change."""

import hashlib
import http.client
import io
import json
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

RUN_DIR = Path(".kodi-review-run")
KODI_REF = ".kodi-ref"
KODI_RAW = "https://raw.githubusercontent.com/xbmc/xbmc"
KODI_ARCHIVES = "https://github.com/xbmc/"
KODI_PULL = "https://github.com/xbmc/xbmc/pull"
MIRROR = "https://mirrors.kodi.tv/build-deps/sources"
TARGET, NATIVE = "tools/depends/target", "tools/depends/native"
PROJECTS = {
    "cmake": (f"{NATIVE}/cmake/CMAKE-VERSION", ("Modules",)),
    "curl": (f"{TARGET}/curl/CURL-VERSION", ("CMake", "CMakeLists.txt", "include", "lib")),
    "ffmpeg": (f"{TARGET}/ffmpeg/FFMPEG-VERSION",
               ("libavcodec", "libavformat", "libavfilter", "libavutil", "libswscale",
                "libswresample")),
    "fmt": (f"{TARGET}/fmt/FMT-VERSION", ("CMakeLists.txt", "include", "src")),
    "fribidi": (f"{TARGET}/fribidi/FRIBIDI-VERSION", ("lib",)),
    "gettext": (f"{NATIVE}/gettext/GETTEXT-VERSION", ("gettext-tools/its", "gettext-tools/src")),
    "harfbuzz": (f"{TARGET}/harfbuzz/HARFBUZZ-VERSION", ("src",)),
    "libandroidjni": (f"{TARGET}/libandroidjni/LIBANDROIDJNI-VERSION", ("include", "src")),
    "libass": (f"{TARGET}/libass/LIBASS-VERSION", ("libass",)),
    "libbluray": (f"{TARGET}/libbluray/LIBBLURAY-VERSION", ("src",)),
    "libcec": (f"{TARGET}/cec/CEC-VERSION", ("include", "src")),
    "libdvdnav": (f"{TARGET}/libdvdnav/LIBDVDNAV-VERSION", ("src",)),
    "libdvdread": (f"{TARGET}/libdvdread/LIBDVDREAD-VERSION", ("src",)),
    "libnfs": (f"{TARGET}/libnfs/LIBNFS-VERSION",
               ("CMakeLists.txt", "cmake", "include", "lib", "mount", "nfs", "nfs4", "nlm",
                "portmap", "win32")),
    "mariadb": (f"{TARGET}/mariadb/MARIADB-VERSION",
                ("CMakeLists.txt", "cmake", "include", "libmariadb", "plugins")),
    "pcre2": (f"{TARGET}/pcre2/PCRE2-VERSION", ("CMakeLists.txt", "cmake", "src")),
    "python": (f"{TARGET}/python3/PYTHON3-VERSION",
               ("Include", "Lib", "Modules", "Objects", "PC", "Python")),
    "sqlite": (f"{TARGET}/sqlite3/SQLITE3-VERSION", ("sqlite3.c", "sqlite3.h")),
    "swig": (f"{NATIVE}/swig/SWIG-VERSION", ("Lib",)),
    "taglib": (f"{TARGET}/taglib/TAGLIB-VERSION", ("CMakeLists.txt", "taglib")),
    "tinyxml2": (f"{TARGET}/tinyxml2/TINYXML2-VERSION", ("tinyxml2.cpp", "tinyxml2.h")),
    "zstd": (f"{TARGET}/zstd/ZSTD-VERSION", ("build", "lib"))}
TEST_FOLDERS = {"test", "tests"}
FETCH_LIMIT = 10
FETCH_ERRORS = (OSError, http.client.HTTPException, KeyError, ValueError, tarfile.TarError)
TOOLS = [
    {"name": "source",
     "description": "Bring the source of one project Kodi builds with into .kodi-review-run/lib/, "
                    "at the version Kodi pins. Returns its folder; read it with Read and Grep.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["project"],
                     "properties": {"project": {"type": "string", "enum": sorted(PROJECTS)}}}},
    {"name": "pull_request",
     "description": "Bring the whole change of another xbmc/xbmc pull request into "
                    ".kodi-review-run/related/. Returns its file; read it with Read and Grep.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["number"],
                     "properties": {"number": {"type": "integer", "minimum": 1}}}}]


def download(address):
    """Download a public file without a token."""
    ask = urllib.request.Request(address, headers={"User-Agent": "kodi-review"})
    with urllib.request.urlopen(ask, timeout=120) as response:
        return response.read()


def pinned_archive(version_file, ref):
    """Return the address and SHA512 of the archive Kodi pins at a commit."""
    lines = download(f"{KODI_RAW}/{ref}/{version_file}").decode().splitlines()
    fields = dict(line.strip().split("=", 1) for line in lines if "=" in line)
    archive = re.sub(r"\$\((\w+)\)", lambda m: fields[m[1]], fields["ARCHIVE"])
    home = fields.get("BASE_URL", "")
    return (f"{home if home.startswith(KODI_ARCHIVES) else MIRROR}/{archive}",
            fields["SHA512"].lower())


def fetch_project(project):
    """Fetch a project's source into lib/ once its hash matches; return the folder's name."""
    lib = RUN_DIR / "lib"
    done = lib / f".{project}"
    if done.exists():
        return done.read_text()
    version_file, folders = PROJECTS[project]
    address, digest = pinned_archive(version_file, (RUN_DIR / KODI_REF).read_text().strip())
    data = download(address)
    if hashlib.sha512(data).hexdigest() != digest:
        raise ValueError(f"{address} does not match its pinned SHA512")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        wanted = [m for m in tar.getmembers()
                  if f"{m.name.partition('/')[2]}/".startswith(tuple(f"{f}/" for f in folders))
                  and not TEST_FOLDERS & set(m.name.split("/"))]
        if not wanted:
            raise ValueError(f"{address} has none of the expected folders")
        tar.extractall(lib, members=wanted, filter="data")
    folder = wanted[0].name.split("/")[0]
    done.write_text(folder)
    return folder


def source(project):
    """Bring in a project's source; return the text that says where it is or why it is not."""
    try:
        folder = fetch_project(project)
    except FETCH_ERRORS as err:
        return f"No source for {project}: {err!r}"
    return f"The source of {project} is in {RUN_DIR}/lib/{folder}/"


def pull_request(number):
    """Bring in a pull request's diff; return the text that says where it is or why it is not."""
    path = RUN_DIR / "related" / f"{number}-whole.diff"
    if not path.exists():
        try:
            diff = download(f"{KODI_PULL}/{number}.diff")
        except FETCH_ERRORS as err:
            return f"No diff for pull request {number}: {err!r}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(diff)
    return f"The whole change of pull request {number} is in {path}"


def skip_in_searches(text):
    """Skip a lookup's folder or file in searches of the whole tree, through .ignore."""
    found = re.search(rf"{re.escape(str(RUN_DIR))}/(\S+)$", text)
    if found:
        with (RUN_DIR / ".ignore").open("a") as rules:
            rules.write(f"{found[1]}\n")


def call(name, given, used):
    """Call one lookup and return its text; each known one counts against the run's limit."""
    if len(used) >= FETCH_LIMIT:
        return f"No more lookups: this run has used its {FETCH_LIMIT}."
    project, number = given.get("project"), given.get("number")
    if name == "source" and project in PROJECTS:
        text = source(project)
    elif name == "pull_request" and type(number) is int and number > 0:
        text = pull_request(number)
    else:
        return "Unknown lookup: name a listed project or give a pull request's number."
    used.append(text)
    skip_in_searches(text)
    return text


def answer(message, used):
    """Answer one Model Context Protocol request; a tools/call runs its lookup."""
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "lookup", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        text = call(params.get("name"), params.get("arguments") or {}, used)
        result = {"content": [{"type": "text", "text": text}]}
    else:
        return {"jsonrpc": "2.0", "id": message["id"],
                "error": {"code": -32601, "message": "Method not found"}}
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}


def serve():
    """Serve the lookups over standard input and output until the input ends."""
    used = []
    for line in sys.stdin:
        message = json.loads(line)
        if "id" in message:
            print(json.dumps(answer(message, used)), flush=True)


if __name__ == "__main__":
    serve()
