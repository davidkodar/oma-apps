# Oma Apps

**[Open the store: davidkodar.github.io/oma-apps](https://davidkodar.github.io/oma-apps/)**

[![The store, with search, filters and a row of new apps](preview.png)](https://davidkodar.github.io/oma-apps/)

A web store for community [Omarchy](https://omarchy.org) apps, with no server behind it. A GitHub Action searches GitHub every six hours and writes `apps.json`; GitHub Pages serves a static page that reads it.

Community project, not affiliated with Omarchy.

## List your app

1. Add the topic `omarchy-app` to your GitHub repository.
2. Optionally, add an `omarchy-app.toml` at the root of your default branch.

It shows up after the next crawl. There is nothing to submit and nobody to ask.

### `omarchy-app.toml`

Every field is optional, and the file may be empty.

| Field | Type | Without it |
|---|---|---|
| `name` | string | Repository name |
| `tagline` or `description` | string | GitHub description |
| `category` | string | Guessed from the name, description and topics |
| `tags` | list of strings | GitHub topics |
| `author` | string | Repository owner |
| `license` | string | License GitHub detected |
| `icon` | path or URL | None |
| `screenshot` or `screenshots` | path or URL, or a list | Screenshots in the README |
| `install` | string | See below |

```toml
name = "My App"
tagline = "One sentence about what it does"
category = "Utilities"
tags = ["wayland", "tui"]
icon = "assets/icon.png"
screenshot = "assets/screenshot.png"
install = "yay -S my-app"
```

- Categories: `AI`, `Development`, `Education`, `Games`, `Graphics`, `Internet`, `Media`, `Office`, `System`, `Utilities`. freedesktop names such as `AudioVideo` work too. Without a category the crawler guesses, and uses `Community` when it cannot. `categories.txt` corrects wrong guesses; the author's own choice always wins.
- Images are paths in your repository, or `https` URLs on GitHub.
- `install` must be one line of at most 500 characters, without invisible characters. Otherwise it is ignored.

An existing [`omastore.toml`](https://github.com/KitsuneForgering/OmaStore) is read the same way. If both files exist, `omarchy-app.toml` is used.

### Install command

Without an `install` field, the first of these that exists is used:

1. The release file declared in `[linux.<arch>]` (OmaStore's format)
2. A `.pkg.tar.*` package in the latest release
3. An AppImage in the latest release
4. `install.sh` at the repository root
5. A Linux archive in the latest release, with its program linked into `~/.local/bin`
6. `git clone`

If a release has several files of the same kind, one named after the repository goes first.

## What gets indexed

| Found through | Condition |
|---|---|
| Topic `omarchy-app` or `omarchy-apps` | Always listed |
| `omarchy-app.toml` or `omastore.toml` at the repository root | Always listed |
| Topic `omarchy` or `omarchy-linux` | At least 10 stars, 30 days old, a Linux release, and not a theme, plugin or dotfiles |

Each app gets its own page at `app/<owner>/<repo>/`, with a preview when the link is shared in a chat.

**Activity** comes from the last commit on the default branch: active up to 60 days, quiet up to 180, then "maybe abandoned".

**New** means it joined in the last 60 days and is ready to install.

**Ready to install** means the command leaves something you can start. For a Linux archive, the crawler lists its contents to find the program, without unpacking or running it, and remembers the answer in `archives.json`.

Forks, archived repositories and templates are skipped, and so are apps whose latest release only has files for Windows or macOS. Repositories that re-upload another app with the same manifest are dropped in favour of the one with most stars.

### Reporting or removing an app

Every app page has links to report the app or, for its author, to have it removed. Both open an issue here. Maintainers remove a repository or an account by adding it to `blocklist.txt`; it is gone after the next crawl. Authors who opted in can also just take the topic or manifest away.

**Apps are not checked by Oma Apps.** Anyone can add the topic, and an install command can do anything. Read it before running it.

## Command line

`oma-hub` needs `curl` and `jq`.

```sh
mkdir -p ~/.local/bin && curl -fsSL https://davidkodar.github.io/oma-apps/oma-hub -o ~/.local/bin/oma-hub && chmod +x ~/.local/bin/oma-hub
oma-hub search calendar
oma-hub install t4t5/rencal
```

It shows the command and asks before running it.

## Run your own

1. Create a public repository with these files. Private repositories need a paid plan for Pages.
2. **Settings → Actions → General → Workflow permissions**: choose **Read and write permissions**.
3. **Settings → Pages**: choose **Deploy from a branch**, then `main` and `/ (root)`.
4. **Actions → Crawl → Run workflow** for the first crawl.
5. Change the address in `oma-hub`, `index.html`, `404.html` and this file.

### Finding manifests reliably

Topics are always found. Searching for manifest files uses GitHub's code search, which often turns away the built-in Actions token. The crawl then keeps the apps it already knows, but misses new repositories that have a manifest and no topic.

To fix that, create a fine-grained personal access token with **Public repositories** access and no other permissions, and save it as the repository secret `CRAWL_TOKEN`.

GitHub pauses scheduled workflows after 60 days without repository activity.

## Develop

Python 3.11 or later, no packages.

```sh
python3 -m http.server --bind 127.0.0.1               # preview at http://localhost:8000
python3 -m unittest                                  # tests
GITHUB_TOKEN=$(gh auth token) python3 crawler.py     # rebuild apps.json
```

## License

[MIT](LICENSE). The listed apps have their own licenses.
