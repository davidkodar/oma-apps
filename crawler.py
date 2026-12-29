#!/usr/bin/env python3
"""Build apps.json, stats.json and a page per app from public GitHub repositories.

Two ways in:

* listed:     the author opted in, with an `omarchy-app` topic or an
              `omarchy-app.toml` / `omastore.toml` at the repository root.
* discovered: the repository only carries a general Omarchy topic. It has to
              look like an app and ship an installable Linux release.

Standard library only. Needs GITHUB_TOKEN (locally: GITHUB_TOKEN=$(gh auth token)).
"""

import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import pages

ROOT = Path(__file__).resolve().parent
API = "https://api.github.com"
MAX_WAIT = 900  # seconds spent on rate limits per crawl, well under the job timeout
MAX_CODE_WAIT = 120  # code search often stays closed to the Actions token, so give up early
waited = 0.0

LISTED_TOPICS = ("omarchy-app", "omarchy-apps")
DISCOVERY_TOPICS = ("omarchy", "omarchy-linux")
DISCOVERY_MIN_STARS = 10
DISCOVERY_MIN_DAYS = 30  # stars can be bought; time gives others a chance to look
MANIFESTS = ("omarchy-app.toml", "omastore.toml")  # first match wins

# Discovered repositories matching these are not apps.
NOT_APP_TOPICS = {
    "omarchy-theme", "omarchy-themes", "omarchy-plugin", "omarchy-plugins",
    "omarchy-shell", "omarchy-bar", "quickshell-plugin", "hyprland-plugin",
    "waybar-themes", "waybar-theme", "dotfiles", "awesome-list", "awesome",
    "wallpapers", "nixos", "nix-flake", "linux-distribution", "operating-system",
    "virtualization",
}
NOT_APP_NAME = re.compile(r"theme|dotfiles|^dots$|wallpaper|^awesome|plugin|template", re.I)
NOT_APP_TEXT = re.compile(r"\bomarchy(?: [\w-]+)? plugin\b", re.I)
NOT_APP_KINDS = {"theme", "plugin", "extension", "dotfiles"}

DEFAULT_CATEGORY = "Community"
CATEGORIES = {  # freedesktop categories and common GitHub topics
    "Media": "audiovideo audio video audiovideoediting player recorder music music-player "
             "video-editor podcast radio media-player",
    "Graphics": "graphics photography rastergraphics vectorgraphics 2dgraphics 3dgraphics "
                "photo-editor photo-editing raw-editor image-editor design",
    "Office": "office spreadsheet wordprocessor presentation calendar texteditor email mail "
              "email-client markdown notes note-taking productivity finance projectmanagement",
    "Development": "development ide database debugger webdevelopment developer-tools git sql "
                   "terminal-multiplexer database-client",
    "AI": "ai artificialintelligence ai-agent ai-agents llm local-llm coding-agent speech-to-text "
          "dictation voice-assistant",
    "Internet": "network internet webbrowser chat instantmessaging filetransfer remoteaccess "
                "remote-desktop airdrop vpn tailscale messaging browser rss",
    "Games": "game games gaming arcadegame game-launcher emulator steam",
    "System": "system settings monitor filemanager file-manager terminalemulator terminal-emulator "
              "packagemanager security monitoring hyprland-config backup system-monitor",
    "Utilities": "utility utilities accessibility calculator clock archiving screenshot launcher "
                 "clipboard annotations cli tui",
    "Education": "education science",
}
# Words that say what an app is for, looked up in its name, description and topics.
CLUES = {category: re.compile(rf"\b(?:{words})\b", re.I) for category, words in {
    "Media": r"music|audio|video editor|video|equali[sz]er|headphones|podcasts?|radio|sequencer|webcam|youtube|"
             r"(?:screen )?recordings?|screen recorder|media player|subsonic|spotify|motion",
    "Graphics": r"photos?|photography|image (?:viewer|editor)|raw (?:editor|photo)|pixel art|drawing|design suite|"
                r"animation|photo gallery|wallpapers?",
    "Office": r"calendars?|e-?mail|mail|spreadsheets?|presentations?|slides?|notes?|to-?dos?|pdfs?|documents?|"
              r"markdown|xlsx|docx|excel|ebooks?|bookshelf|contacts|reminders|kanban|screenplay",
    "Development": r"git client|code editor|ide|database|sql|developers?|developer tools|mermaid|plantuml|jira|"
                   r"mobile (?:app )?development|debugger|api client",
    "AI": r"(?:coding|ai) agents?|agents?|speech[ -]to[ -]text|voice[ -]to[ -]text|dictation|voice input|"
          r"voice typing|transcri\w+|chatbot|local llm|harness",
    "Internet": r"browser|vpn|rdp(?: server)?|vnc|remote desktop|localsend|airdrop|file (?:sharing|transfer)|rss|"
                r"feed reader|speed ?test|chat|messag(?:es|ing)|torrents?|screen sharing",
    "Games": r"games?|gaming|minecraft|steam|emulators?",
    "System": r"file (?:manager|explorer)|system monitor|monitors?|disk (?:space|usage)|terminal emulator|native terminal|remote control|control your (?:\w+ )?(?:pc|computer)|"
              r"keybindings?|workspaces?|window manager|session (?:save|manager)|app ?store|package manager|"
              r"fleet|mdm|screen time|settings|install and update|install and launch",
    "Utilities": r"calculator|clipboard|screenshots?|annotat\w+|backups?|back up|bootable|usb|timer|converter|launcher|"
                 r"password manager",
    "Education": r"learning|flashcards?|education\w*|language learning",
}.items()}

# Repository (lower case) -> category, from categories.txt.
corrections = {}
CATEGORY_OF = {word: cat for cat, words in CATEGORIES.items() for word in words.split()}

IMAGE_HOSTS = ("github.com", "githubusercontent.com")
RASTER = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif")
BADGE = re.compile(r"badge|shields|/workflows/|star-history|sponsor|ko-?fi|coffee|visitor", re.I)
LOGO = re.compile(r"logo|icon|banner|avatar|wordmark", re.I)
SHOT = re.compile(r"screen|preview|demo|shot|main|window|/ui", re.I)

ARCHES = {
    "x86_64": re.compile(r"x86[_-]64|amd64|x64", re.I),
    "aarch64": re.compile(r"aarch64|arm64", re.I),
}
# Linking a downloaded program under one of these names would shadow the real one.
RESERVED = set("sudo su ssh scp git ls cat cp mv rm cd sh bash zsh fish env python python3 node npm "
               "curl wget tar pacman yay systemctl top ps kill find grep sed awk vim nvim nano code "
               "man less make gcc cargo docker test which open oma-hub omarchy".split())
MAX_ARCHIVE = 400_000_000  # bytes; larger archives are not looked into
NOT_PROGRAM = re.compile(r"\.(so[\d.]*|sh|py|js|desktop|svg|png|txt|md|json|toml|service|dll|exe|a|o|1)$|(un)?install(er)?$|setup$", re.I)

# What was found inside release files, by download URL:
# archives: [path of the program, command name], or [] if unclear.
# packages: download URLs of the packages it needs from the same release.
programs = {}

FOREIGN_FILE = re.compile(r"\.(msi|msix|exe|dmg)$", re.I)
SIDE_FILE = re.compile(r"sha(256|512)|checksum|\.(txt|md|json|ya?ml|sig|asc|minisig|blockmap)$", re.I)
OTHER_ARCH = re.compile(r"i[36]86|[-_.](386|x86|32-?bit)(?![-_]?64)|x86[-_]32|armv\d|armhf|riscv|ppc64|s390", re.I)
OTHER_OS = re.compile(r"darwin|macos|osx|apple|windows|win(?:32|64)|freebsd|android|\.exe", re.I)


class GitHubError(Exception):
    pass


# --- GitHub ------------------------------------------------------------------

def request(path, payload=None, attempts=5, max_wait=MAX_WAIT):
    """Call the API as JSON, waiting out rate limits and retrying brief faults."""
    global waited
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
        "User-Agent": "omarchy-app-index",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    body = json.dumps(payload).encode() if payload is not None else None
    problem = ""
    for attempt in range(attempts):
        wait = 2 ** attempt * 2
        try:
            req = urllib.request.Request(API + path, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            text = error.read().decode(errors="replace")[:300]
            problem = f"HTTP {error.code}: {text}"
            limited = error.code == 429 or (error.code == 403 and "rate limit" in text.lower())
            if limited:
                if error.headers.get("Retry-After", "").isdigit():
                    wait = int(error.headers["Retry-After"])
                elif error.headers.get("X-RateLimit-Remaining") == "0":
                    wait = int(error.headers["X-RateLimit-Reset"]) - time.time() + 1
                else:
                    wait = 60
                if waited + wait > max_wait:
                    break
            elif error.code < 500:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as error:
            problem = str(error)
        if attempt < attempts - 1:
            wait = max(wait, 1)
            print(f"  {path[:60]}: retrying in {wait:.0f}s ({problem[:80]})", file=sys.stderr)
            waited += wait
            time.sleep(wait)
    raise GitHubError(f"{path.split('?')[0]}: {problem}")


def search(kind, query, **extra):
    """Yield every search hit. GitHub serves at most 1000 per query."""
    seen = 0
    for page in range(1, 11):
        params = urllib.parse.urlencode({"q": query, "per_page": 100, "page": page, **extra})
        data = request(f"/search/{kind}?{params}",
                       max_wait=MAX_CODE_WAIT if kind == "code" else MAX_WAIT)
        if data.get("incomplete_results"):
            print(f"  warning: partial results for {query!r}", file=sys.stderr)
        yield from data["items"]
        seen += len(data["items"])
        if not data["items"] or seen >= data["total_count"]:
            return


DETAILS = """
query($ids: [ID!]!) { nodes(ids: $ids) { ... on Repository {
  id nameWithOwner name description url homepageUrl
  isFork isArchived isDisabled isPrivate isTemplate
  stargazerCount pushedAt createdAt
  defaultBranchRef { target { ... on Commit { committedDate } } }
  owner { login } licenseInfo { spdxId name }
  repositoryTopics(first: 20) { nodes { topic { name } } }
  latestRelease { tagName publishedAt releaseAssets(first: 100) { nodes { name downloadUrl size } } }
  installer: object(expression: "HEAD:install.sh") { ... on Blob { byteSize } }
  manifest0: object(expression: "HEAD:omarchy-app.toml") { ... on Blob { text } }
  manifest1: object(expression: "HEAD:omastore.toml") { ... on Blob { text } }
  readme0: object(expression: "HEAD:README.md") { ... on Blob { text } }
  readme1: object(expression: "HEAD:readme.md") { ... on Blob { text } }
} } }
"""


def fetch_details(ids):
    def fetch(batch):
        data = request("/graphql", {"query": DETAILS, "variables": {"ids": batch}})
        nodes = (data.get("data") or {}).get("nodes")
        if nodes is None:
            raise GitHubError(f"graphql: {data.get('errors')}")
        return [node for node in nodes if node]

    batches = [ids[start:start + 20] for start in range(0, len(ids), 20)]
    with ThreadPoolExecutor(4) as pool:
        return [repo for repos in pool.map(fetch, batches) for repo in repos]


# --- Cleaning ----------------------------------------------------------------

def clean(value, limit=300):
    """One line of printable text. Everything here was written by strangers."""
    if not isinstance(value, str):
        return ""
    text = "".join(" " if c in "\n\r\t" else c for c in value
                   if c in "\n\r\t" or not unicodedata.category(c).startswith("C"))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def safe_command(value):
    """The author's install command, or "" if it could hide something.

    A line break would run on paste, and invisible characters can disguise
    what is being copied.
    """
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if len(value) > 500 or any(unicodedata.category(c)[0] == "C" or
                               unicodedata.category(c) in ("Zl", "Zp") for c in value):
        return ""
    return value


def image_url(value, repo):
    """Resolve a repository path or GitHub URL to an https image URL."""
    if not isinstance(value, str) or not value.strip():
        return ""
    value = value.strip()
    raw = f"https://raw.githubusercontent.com/{repo['nameWithOwner']}/HEAD/"
    parts = urllib.parse.urlsplit(value)
    if parts.scheme or value.startswith("//"):
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or not any(
                host == h or host.endswith("." + h) for h in IMAGE_HOSTS):
            return ""
        blob = re.match(r"/([^/]+/[^/]+)/(?:blob|raw)/(.+)", parts.path)
        if host == "github.com" and blob:
            return f"https://raw.githubusercontent.com/{blob[1]}/{blob[2]}"
        return value
    path = urllib.parse.unquote(parts.path).lstrip("/")
    path = str(PurePosixPath(path)) if path else ""
    if not path or ".." in path.split("/"):
        return ""
    return raw + urllib.parse.quote(path)


def readme_screenshots(repo):
    """Likely screenshots from the README, best first."""
    text = next((repo[k]["text"] for k in ("readme0", "readme1")
                 if repo.get(k) and repo[k].get("text")), "")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    found = []
    pattern = r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)|<img\b([^>]*)>"
    for match in re.finditer(pattern, text, re.I):
        alt, source, attributes = match.groups()
        if attributes is not None:
            src = re.search(r"\bsrc\s*=\s*[\"']([^\"']+)", attributes, re.I)
            source, alt = (src[1] if src else ""), attributes
        path = urllib.parse.urlsplit(source).path.lower()
        attachment = "/user-attachments/assets/" in path
        if BADGE.search(source) or not (path.endswith(RASTER) or attachment):
            continue
        url = image_url(source, repo)
        if url:
            found.append((url, f"{alt} {path}"))
    shots = [u for u, label in found if SHOT.search(label) and not LOGO.search(label)]
    plain = [u for u, label in found if not LOGO.search(label)]
    return list(dict.fromkeys(shots or plain[:1]))


def guess_category(name, description, topics):
    """The category whose words fit best, or "" when nothing does.

    What a project says about itself counts more than its topics, and what it
    says first counts most.
    """
    text = f"{name}. {description}"
    labels = " ".join(topics).replace("-", " ")
    scores = {}
    for category, pattern in CLUES.items():
        found = list(pattern.finditer(text))
        score = 3 * len({m[0].lower() for m in found}) + min(2, len({m[0].lower() for m in pattern.finditer(labels)}))
        if score:
            scores[category] = (score, -found[0].start() if found else -len(text))
    if not scores:
        # Plenty of apps use some AI. It is what they are for only if nothing else is.
        known = next((CATEGORY_OF[t] for t in topics if CATEGORY_OF.get(t, "AI") != "AI"), "")
        return known or ("AI" if re.search(r"\b(ai|llm|agentic)\b", f"{text} {labels}", re.I) else "")
    first = max(scores, key=lambda c: scores[c][1])
    return max(scores, key=lambda c: (scores[c][0] + 2 * (c == first), scores[c][1]))


def pick_category(repo, manifest, topics):
    """The author's choice, then our correction, then the best guess."""
    declared = manifest.get("category") or manifest.get("categories") or []
    declared = [declared] if isinstance(declared, str) else declared
    names = {name.lower(): name for name in CATEGORIES}
    for word in declared if isinstance(declared, list) else []:
        word = clean(word, 24).lower()
        if CATEGORY_OF.get(word) or names.get(word):
            return CATEGORY_OF.get(word) or names[word]
    fixed = corrections.get(repo["nameWithOwner"].lower())
    description = " ".join(clean(manifest.get(k)) for k in ("tagline", "summary", "description"))
    return fixed or guess_category(clean(manifest.get("name")) or repo["name"],
                                   f"{description} {clean(repo.get('description'))}".strip(),
                                   topics) or DEFAULT_CATEGORY


def read_corrections(text):
    """Lines of `owner/name Category`, for apps the guess gets wrong."""
    rows = (line.split("#")[0].split() for line in text.splitlines())
    return {row[0].lower(): row[1] for row in rows if len(row) == 2 and row[1] in CATEGORIES}


# --- Install command ---------------------------------------------------------

def asset_type(name):
    lower = name.lower()
    if re.search(r"\.pkg\.tar\.(zst|xz|gz)$", lower):
        return "" if "-debug-" in lower else "package"
    if lower.endswith(".appimage"):
        return "appimage"
    if re.search(r"\.(tar\.(gz|xz|zst|bz2)|tgz)$", lower):
        return "archive"
    return ""


def linux_table(manifest, arch):
    """The manifest's [linux.<arch>] table, under any of OmaStore's spellings."""
    linux = manifest.get("linux")
    for name in {"x86_64": ("x86_64", "amd64", "x64"), "aarch64": ("aarch64", "arm64")}[arch]:
        if isinstance(linux, dict) and isinstance(linux.get(name), dict):
            return linux[name]
    return {}


def program_names(repo_name):
    """What an app's program is likely called, judging by its repository."""
    base = re.sub(r"\.\w+$", "", repo_name.lower())
    return list(dict.fromkeys((base, re.sub(r"^omarchy[-_]|[-_](omarchy|linux|gpui|cli)$", "", base))))


def pick_asset(repo, manifest, arch):
    """Return (asset, declared): the author's pattern first, then the best guess."""
    release = repo.get("latestRelease")
    if not release:
        return None, False
    assets = [a for a in release["releaseAssets"]["nodes"] if asset_type(a["name"])]
    version = re.sub(r"^\D*(?=\d)", "", release["tagName"])

    def declared(machine):
        pattern = linux_table(manifest, machine).get("asset")
        if not isinstance(pattern, str):
            return None
        pattern = pattern.replace("{version}", version).replace("{tag}", release["tagName"])
        return next((a for a in assets if fnmatch.fnmatchcase(a["name"], pattern)), None)

    if isinstance(linux_table(manifest, arch).get("asset"), str):
        if any(declared(machine) for machine in ARCHES):
            # A pattern that matches nothing means "not released for this machine".
            return declared(arch), True
        # None of the names exist, so they are out of date. A package or AppImage is
        # plainly the app; an archive could be anything, so leave that to the author.
        assets = [a for a in assets if asset_type(a["name"]) != "archive"]

    def suits(name):
        if OTHER_OS.search(name) or OTHER_ARCH.search(name):
            return False
        if ARCHES[arch].search(name):
            return True
        if any(p.search(name) for p in ARCHES.values()):
            return False
        kind = asset_type(name)
        if kind == "package":
            return "-any." in name
        return arch == "x86_64" and (kind == "appimage" or "linux" in name.lower())

    def named_after_app(name):
        return any(re.match(re.escape(n) + r"(?![a-z])", name.lower()) for n in program_names(repo["name"]))

    # Releases may carry the parts an app runs on, such as Electron, next to the app itself.
    order = ("package", "appimage", "archive")
    fits = sorted((a for a in assets if suits(a["name"])),
                  key=lambda a: (order.index(asset_type(a["name"])), not named_after_app(a["name"]),
                                 "musl" in a["name"], len(a["name"])))
    return next(iter(fits), None), False


def only_for_others(repo):
    """Whether the latest release has files for Windows or macOS and nothing else."""
    names = [a["name"] for a in (repo.get("latestRelease") or {"releaseAssets": {"nodes": []}})["releaseAssets"]["nodes"]]
    files = [n for n in names if not SIDE_FILE.search(n)]
    return bool(files) and all(FOREIGN_FILE.search(n) or (OTHER_OS.search(n) and "linux" not in n.lower())
                               for n in files)


def tar_flag(name):
    return {"xz": "J", "zst": " --zstd", "bz2": "j"}.get(name.rsplit(".", 1)[-1].lower(), "z")


def pick_program(listing, repo_name):
    """Find the app's program in `tar -tv` output: [path, command name] or []."""
    found = []
    for line in listing.splitlines():
        parts = line.split(None, 5)
        if len(parts) == 6 and re.match(r"-..x", parts[0]):
            path = parts[5].removeprefix("./")
            if re.fullmatch(r"[\w.+-][\w./+-]*", path) and ".." not in path and not NOT_PROGRAM.search(path):
                found.append(path)
    for name in program_names(repo_name):
        exact = [p for p in found if PurePosixPath(p).name.lower() == name]
        if exact:
            best = min(exact, key=lambda p: ("bin" not in p.split("/")[:-1], p.count("/"), p))
            return [best, PurePosixPath(best).name]
        suffixed = [p for p in found if re.match(re.escape(name) + r"[-_](v?\d|linux|x86|aarch|arm|amd)",
                                                 PurePosixPath(p).name.lower())]
        if len(suffixed) == 1:
            return [suffixed[0], name]
    return [found[0], PurePosixPath(found[0]).name] if len(found) == 1 else []


def read_tar(asset, action, *members):
    """Run tar on a release file while downloading it. Returns (ok, output)."""
    command = ["tar", *f"-{action}{tar_flag(asset['name'])}".split(), "-f", "-", *members]
    with tempfile.TemporaryFile("w+", errors="replace") as listing:
        tar = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=listing,
                               stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"})
        try:
            with urllib.request.urlopen(asset["downloadUrl"], timeout=60) as response:
                shutil.copyfileobj(response, tar.stdin, 1 << 20)
        except BrokenPipeError:
            pass  # tar has what it wants, or gave up on a damaged file
        except BaseException:
            tar.kill()
            raise
        finally:
            try:
                tar.stdin.close()
            except BrokenPipeError:
                pass
            status = tar.wait()
        listing.seek(0)
        return status == 0, listing.read()


def inspect_archive(asset, repo_name):
    """Find the program in an archive. Nothing is unpacked to disk or run."""
    if asset["size"] > MAX_ARCHIVE:
        return []
    ok, listing = read_tar(asset, "tv")
    return pick_program(listing, repo_name) if ok else []


def package_name(file_name):
    return re.sub(r"-[^-]+-[^-]+-[^-]+\.pkg\.tar\.\w+$", "", file_name)


def needed_packages(pkginfo, siblings):
    """Which packages of the same release this one depends on, as download URLs."""
    by_name = {package_name(a["name"]): a["downloadUrl"] for a in siblings}
    depends = re.findall(r"^depend = ([^<>=\s]+)", pkginfo, re.M)
    return [by_name[name] for name in dict.fromkeys(depends) if name in by_name]


def sibling_packages(repo, asset, arch):
    return [a for a in repo["latestRelease"]["releaseAssets"]["nodes"]
            if asset_type(a["name"]) == "package" and a["name"] != asset["name"]
            and package_name(a["name"]) != package_name(asset["name"])
            and re.search(rf"-({arch}|any)\.pkg", a["name"])]


def inspect_archives(repos):
    """Fill `programs` for release files that need a look inside."""
    todo = {}
    for repo in repos:
        manifest = read_manifest(repo)[1]
        for arch in ARCHES:
            asset, _ = pick_asset(repo, manifest, arch)
            if not asset or asset["downloadUrl"] in programs:
                continue
            method = install_for(repo, manifest, arch)[1]
            if method == "archive" and not linux_table(manifest, arch).get("exec"):
                todo[asset["downloadUrl"]] = (asset, repo["name"], None)
            elif method == "package" and (siblings := sibling_packages(repo, asset, arch)):
                todo[asset["downloadUrl"]] = (asset, repo["name"], siblings)

    def look(item):
        asset, repo_name, siblings = item
        try:
            if siblings:
                return needed_packages(read_tar(asset, "xO", "--occurrence=1", ".PKGINFO")[1], siblings)
            return inspect_archive(asset, repo_name)
        except (OSError, urllib.error.URLError) as error:
            print(f"  could not read {item[0]['name']}: {error}", file=sys.stderr)
            return None  # try again next time

    with ThreadPoolExecutor(6) as pool:
        for url, result in zip(todo, pool.map(look, todo.values())):
            if result is not None:
                programs[url] = result
    print(f"release files inspected: {len(todo)}")


def command_name(name):
    return f"{name}-app" if name.lower() in RESERVED else name


def asset_command(asset, repo, manifest, arch):
    """Return (install command, name to run it by or "")."""
    slug = re.sub(r"[^a-z0-9._-]+", "-", repo["name"].lower()).strip("-.") or "app"
    url, name, kind = asset["downloadUrl"], asset["name"], asset_type(asset["name"])
    if kind == "package":
        # Not `pacman -U <url>`: pacman demands signatures for remote files.
        urls = [url, *programs.get(url, [])]
        files = [f"~/.cache/{shlex.quote(urllib.parse.unquote(u.rsplit('/', 1)[-1]))}" for u in urls]
        downloads = " ".join(f"{shlex.quote(u)} -o {f}" for u, f in zip(urls, files))
        early = "--fail-early " if len(urls) > 1 else ""
        return f"curl -fL {early}{downloads} && sudo pacman -U {' '.join(files)}", ""
    if kind == "appimage":
        run = command_name(slug)
        return (f"mkdir -p ~/.local/bin && curl -fL {shlex.quote(url)} -o ~/.local/bin/{run}"
                f" && chmod +x ~/.local/bin/{run}"), run
    command = (f"mkdir -p ~/.local/opt/{slug} ~/.local/bin && curl -fL {shlex.quote(url)}"
               f" | tar -x{tar_flag(name)} -f - -C ~/.local/opt/{slug}")
    table = linux_table(manifest, arch)
    binary = table.get("exec")
    if isinstance(binary, str):
        version = re.sub(r"^\D*(?=\d)", "", repo["latestRelease"]["tagName"])
        binary = binary.replace("{version}", version).replace("{tag}", repo["latestRelease"]["tagName"])
        safe = re.fullmatch(r"[\w.+-][\w./+-]*", binary) and ".." not in binary
        program = [binary, PurePosixPath(binary).name] if safe else []
    else:
        program = programs.get(url)
    if not program:
        return command, ""
    run = command_name(program[1])
    return f"{command} && ln -sf ~/.local/opt/{slug}/{program[0]} ~/.local/bin/{run}", run


def install_for(repo, manifest, arch):
    """Return (command, method, name to run it by) for one architecture."""
    declared = safe_command(manifest.get("install"))
    if declared:
        return declared, "custom", ""
    asset, by_author = pick_asset(repo, manifest, arch)
    kind = asset_type(asset["name"]) if asset else ""
    if asset and (by_author or kind != "archive"):
        command, run = asset_command(asset, repo, manifest, arch)
        return command, kind, run
    if repo.get("installer"):
        url = f"https://raw.githubusercontent.com/{repo['nameWithOwner']}/HEAD/install.sh"
        return f"curl -fsSL {url} | bash", "script", ""
    if asset:
        command, run = asset_command(asset, repo, manifest, arch)
        return command, kind, run
    return f"git clone {repo['url']}.git", "source", ""


# --- Catalog -----------------------------------------------------------------

def read_manifest(repo):
    """Return (file name, table). A broken file still counts as opting in."""
    for index, name in enumerate(MANIFESTS):
        blob = repo.get(f"manifest{index}")
        if blob and blob.get("text") is not None:
            try:
                return name, tomllib.loads(blob["text"])
            except tomllib.TOMLDecodeError as error:
                print(f"  {repo['nameWithOwner']}: invalid {name}: {error}", file=sys.stderr)
                return name, {}
    return "", {}


def looks_like_app(name, topics):
    return not (NOT_APP_TOPICS & set(topics) or NOT_APP_NAME.search(name))


def build_entry(repo):
    """Return the catalog entry, or None if the repository does not belong."""
    if any(repo[k] for k in ("isFork", "isArchived", "isDisabled", "isPrivate", "isTemplate")):
        return None
    topics = [n["topic"]["name"] for n in repo["repositoryTopics"]["nodes"]]
    source, manifest = read_manifest(repo)
    if str(manifest.get("kind", "app")).lower() in NOT_APP_KINDS:
        return None

    install, method, run = install_for(repo, manifest, "x86_64")
    install_arm, method_arm, _ = install_for(repo, manifest, "aarch64")
    if method == method_arm == "source" and only_for_others(repo):
        return None  # often a manifest that came along when a Linux app was copied
    listed = bool(source) or any(t in topics for t in LISTED_TOPICS)
    if not listed:
        released = {"package", "appimage", "archive"} & {method, method_arm}
        if not released:  # install.sh may outrank an archive that does exist
            released = any(pick_asset(repo, manifest, arch)[0] for arch in ARCHES)
        age = datetime.now(timezone.utc) - datetime.fromisoformat(repo["createdAt"])
        if (repo["stargazerCount"] < DISCOVERY_MIN_STARS or not released
                or age.days < DISCOVERY_MIN_DAYS or NOT_APP_TEXT.search(repo.get("description") or "")
                or not looks_like_app(repo["name"], topics)):
            return None

    shots = manifest.get("screenshot") or manifest.get("screenshots") or []
    shots = [shots] if isinstance(shots, str) else shots if isinstance(shots, list) else []
    shots = [url for url in (image_url(s, repo) for s in shots) if url]
    shots = (shots or readme_screenshots(repo))[:6]
    branch = repo.get("defaultBranchRef") or {}
    committed = (branch.get("target") or {}).get("committedDate")
    tags = manifest.get("tags")
    tags = [clean(t, 30) for t in tags if clean(t, 30)] if isinstance(tags, list) else []
    licence = repo.get("licenseInfo") or {}
    spdx = licence.get("spdxId")
    entry = {
        "id": repo["nameWithOwner"],
        "name": clean(manifest.get("name"), 60) or clean(repo["name"], 60),
        "description": clean(manifest.get("tagline") or manifest.get("summary")
                             or manifest.get("description") or repo.get("description")),
        "category": pick_category(repo, manifest, topics),
        "tags": (tags or topics)[:12],
        "author": clean(manifest.get("author"), 60) or repo["owner"]["login"],
        "owner": repo["owner"]["login"],
        "stars": repo["stargazerCount"],
        # The default branch, not pushedAt: that one also counts bots' side branches.
        "updated": committed or repo["pushedAt"] or repo["createdAt"],
        "created": repo["createdAt"],
        "repo_url": repo["url"],
        "license": clean(manifest.get("license"), 40)
                   or (spdx if spdx and spdx != "NOASSERTION" else ""),
        "released": (repo.get("latestRelease") or {}).get("publishedAt") or "",
        "version": clean((repo.get("latestRelease") or {}).get("tagName"), 40),
        "icon": image_url(manifest.get("icon"), repo),
        "screenshots": shots,
        "install": install,
        "install_method": method,
        "run": run,
        # False when following the command does not leave a program to start.
        "ready": method != "source" and not (method == "archive" and not run),
        "listed": listed,
        "manifest": source,
    }
    if install_arm != install:
        entry["install_aarch64"] = install_arm
    return entry


def drop_copies(entries, repos):
    """Keep one repository per project.

    People re-upload apps without using GitHub's fork button, manifest included.
    The same declared icon and release files means the same app; the most
    starred repository, then the oldest, is taken to be the original.
    """
    best, unique, dropped = {}, [], []
    for entry in sorted(entries, key=lambda e: (-e["stars"], e["created"])):
        _, manifest = read_manifest(repos[entry["id"]])
        icon, linux = manifest.get("icon"), manifest.get("linux")
        key = json.dumps([icon, linux], sort_keys=True, default=str) if icon and linux else None
        if key and key in best:
            dropped.append(f"{entry['id']} (copy of {best[key]})")
            continue
        if key:
            best[key] = entry["id"]
        unique.append(entry)
    return unique, dropped


def read_json(name, default):
    try:
        return json.loads((ROOT / name).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def main():
    if not os.environ.get("GITHUB_TOKEN"):
        sys.exit("Set GITHUB_TOKEN first, e.g. GITHUB_TOKEN=$(gh auth token) python3 crawler.py")
    previous = read_json("apps.json", [])
    programs.update(read_json("archives.json", {}))
    blocked = {line.split("#")[0].strip().lower()
               for line in (ROOT / "blocklist.txt").read_text().splitlines()} - {""}
    corrections.update(read_corrections((ROOT / "categories.txt").read_text()))
    ids = {}

    for topic in LISTED_TOPICS + DISCOVERY_TOPICS:
        query = f"topic:{topic} fork:false archived:false"
        if topic in DISCOVERY_TOPICS:
            query += f" stars:>={DISCOVERY_MIN_STARS}"
        hits = list(search("repositories", query, sort="stars"))
        if topic in DISCOVERY_TOPICS:
            hits = [h for h in hits if looks_like_app(h["name"], h["topics"])]
        ids.update((h["node_id"], h["full_name"]) for h in hits)
        print(f"topic {topic}: {len(hits)}")

    for name in reversed(MANIFESTS):  # the common one first, while there is quota
        try:
            hits = [h for h in search("code", f"filename:{name} path:/") if h["path"] == name]
        except GitHubError as error:
            # Code search is the flakiest API; apps already known are kept below.
            print(f"warning: code search failed, using known apps. {error}", file=sys.stderr)
            hits = []
        ids.update((h["repository"]["node_id"], h["repository"]["full_name"]) for h in hits)
        print(f"file {name}: {len(hits)}")

    # Search indexes drop repositories now and then, so re-check what we had.
    known = {name.lower() for name in ids.values()}
    for app in previous:
        if app["id"].lower() not in known:
            try:
                ids[request(f"/repos/{app['id']}")["node_id"]] = app["id"]
            except GitHubError as error:
                print(f"  {app['id']} is gone: {error}", file=sys.stderr)

    repos = {r["nameWithOwner"]: r for r in fetch_details(list(ids))}
    repos = {name: repo for name, repo in repos.items()
             if name.lower() not in blocked and repo["owner"]["login"].lower() not in blocked}
    entries = [entry for entry in map(build_entry, repos.values()) if entry]
    apps, copies = drop_copies(entries, repos)
    inspect_archives([repos[app["id"]] for app in apps])
    apps = [build_entry(repos[app["id"]]) for app in apps]

    # When an app joined the catalog. The first crawl has nothing better than its creation date.
    before = {app["id"]: app for app in previous}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    for app in apps:
        old = before.get(app["id"])
        app["added"] = old.get("added", app["created"]) if old or not previous else now
    for copy in copies:
        print(f"  skipped {copy}")
    apps.sort(key=lambda a: (-a["stars"], a["id"].lower()))

    if len(apps) < len(previous) / 2:
        sys.exit(f"Refusing to shrink the catalog from {len(previous)} to {len(apps)} apps.")
    urls = {a["downloadUrl"] for app in apps
            for a in (repos[app["id"]].get("latestRelease") or {"releaseAssets": {"nodes": []}})["releaseAssets"]["nodes"]}
    kept = {url: programs[url] for url in sorted(programs) if url in urls}
    (ROOT / "archives.json").write_text(json.dumps(kept, indent=2) + "\n")
    pages.write(ROOT, apps)
    if apps == previous:
        print("No changes.")
        return
    stats = {
        "total": len(apps),
        "listed": sum(a["listed"] for a in apps),
        "last_updated": now,
        "categories": dict(Counter(a["category"] for a in apps).most_common()),
    }
    for name, data in (("apps.json", apps), ("stats.json", stats)):
        (ROOT / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(f"Wrote {len(apps)} apps ({stats['listed']} listed by their authors).")


if __name__ == "__main__":
    main()
