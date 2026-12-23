"""Write app/<owner>/<repo>/index.html: one static page per app.

Static, so that chat apps can read the title and picture when a link is shared.
"""

import os
import shutil
from html import escape
from urllib.parse import quote

METHODS = {
    "package": "Installs the release package with pacman. It asks for your password.",
    "appimage": "Downloads the AppImage to ~/.local/bin.",
    "archive": "Unpacks the release into ~/.local/opt and links the program into ~/.local/bin.",
    "script": "Runs the project's install.sh. Read it first: it can do anything.",
    "source": "This project has no Linux release yet, so this only downloads its source code.",
    "custom": "Install command written by the author.",
}
UNPACK_ONLY = "Unpacks the release into ~/.local/opt. Look in that folder for how to start it."

PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' https://github.com https://*.githubusercontent.com https://*.s3.amazonaws.com; base-uri 'none'; form-action 'none'">
  <meta name="referrer" content="no-referrer">
  <title>{name} for Omarchy: Oma Apps</title>
  <meta name="description" content="{description}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="Oma Apps">
  <meta property="og:title" content="{name}">
  <meta property="og:description" content="{description}">
  <meta property="og:url" content="{url}">
{image}  <link rel="icon" href="../../../icon.svg">
  <link rel="stylesheet" href="../../../style.css">
</head>
<body>
  <header class="bar">
    <a class="button" href="../../../" data-back>← Back to apps</a>
    <a class="logo" href="../../../">Oma Apps</a>
  </header>
  <main class="detail">
    <div class="detail-head">
      {icon}
      <div>
        <h1>{name}</h1>
        <p class="byline">by <a href="https://github.com/{owner}">{author}</a></p>
      </div>
    </div>
    <p class="lead">{description}</p>
    <p class="actions"><a class="button primary" href="{repo_url}">View on GitHub</a>
      <a class="button" href="{repo_url}#readme">Read the README</a>
      <button class="button" type="button" data-share>Copy link</button></p>
    <section>
      <h2>Install</h2>
      <p class="soft">{method}</p>
      <pre id="install" class="wrap">{install}</pre>
      <button class="button" type="button" data-copy="install">Copy command</button>
{run}{arm}      <p class="soft">Nobody has reviewed this app. Check the repository before you run anything.</p>
    </section>
{gallery}    <section class="facts">
      <h2>Details</h2>
      <dl>
{facts}      </dl>
    </section>
  </main>
  <script src="../../../common.js"></script>
  <script src="../../../detail.js"></script>
</body>
</html>
"""


def site_url():
    owner, _, repo = os.environ.get("GITHUB_REPOSITORY", "davidkodar/oma-apps").partition("/")
    return f"https://{owner.lower()}.github.io/{repo}/"


def render(app):
    e = {key: escape(value) for key, value in app.items() if isinstance(value, str)}
    shots = app["screenshots"]
    picture = escape((shots or [app["icon"]])[0])
    image = f'  <meta property="og:image" content="{picture}">\n' if picture else ""
    if shots:
        image += '  <meta name="twitter:card" content="summary_large_image">\n'
    icon = f'<img class="app-icon" src="{e["icon"]}" alt="">' if app["icon"] else ""
    gallery = ""
    if shots:
        items = "".join(f'        <a href="{escape(s)}"><img src="{escape(s)}" alt="Screenshot {n} of {e["name"]}" '
                        f'loading="lazy"></a>\n' for n, s in enumerate(shots, 1))
        gallery = f'    <section>\n      <h2>Screenshots</h2>\n      <div class="gallery">\n{items}      </div>\n    </section>\n'
    run = f"      <p>Then start it with <code>{e['run']}</code>.</p>\n" if app["run"] else ""
    arm = ""
    if app.get("install_aarch64"):
        arm = (f'      <details><summary>On an ARM computer</summary><pre id="arm" class="wrap">{e["install_aarch64"]}</pre>'
               '<button class="button" type="button" data-copy="arm">Copy command</button></details>\n')
    date = lambda iso: f'<time datetime="{escape(iso)}">{escape(iso[:10])}</time>'
    facts = [
        ("Last commit", f'<span data-activity="{e["updated"]}">{date(app["updated"])}</span>'),
        ("Latest release", f'{e["version"]} {date(app["released"])}' if app["released"] else "None"),
        ("Project started", date(app["created"])),
        ("Stars", f'{app["stars"]:,}'),
        ("Category", e["category"]),
        ("License", e["license"] or "Not stated"),
        ("Listed by", "The author" if app["listed"] else "Found through its Omarchy topic"),
        ("Tags", escape(", ".join(app["tags"]))),
    ]
    method = UNPACK_ONLY if app["install_method"] == "archive" and not app["run"] else METHODS[app["install_method"]]
    return PAGE.format(
        name=e["name"], author=e["author"], owner=quote(app["owner"]), repo_url=e["repo_url"],
        description=e["description"] or "No description.", url=escape(f"{site_url()}app/{app['id']}/"),
        image=image, icon=icon, gallery=gallery, run=run, arm=arm, install=e["install"], method=escape(method),
        facts="".join(f"        <dt>{k}</dt><dd>{v}</dd>\n" for k, v in facts if v))


def write(root, apps):
    """Replace every app page. The folder holds nothing else."""
    shutil.rmtree(root / "app", ignore_errors=True)
    for app in apps:
        folder = root / "app" / app["id"]
        folder.mkdir(parents=True)
        (folder / "index.html").write_text(render(app))
