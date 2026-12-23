import io
import os
import unittest
import urllib.error
from unittest import mock

import crawler


def repo(**changes):
    base = {
        "nameWithOwner": "ann/tool", "name": "tool", "description": "A tool",
        "url": "https://github.com/ann/tool", "owner": {"login": "ann"},
        "isFork": False, "isArchived": False, "isDisabled": False,
        "isPrivate": False, "isTemplate": False, "stargazerCount": 50,
        "pushedAt": "2026-01-02T00:00:00Z", "createdAt": "2026-01-01T00:00:00Z",
        "licenseInfo": {"spdxId": "MIT"}, "repositoryTopics": {"nodes": []},
        "latestRelease": None, "installer": None,
        "manifest0": None, "manifest1": None, "readme0": None, "readme1": None,
    }
    return base | changes


def topics(*names):
    return {"nodes": [{"topic": {"name": n}} for n in names]}


def release(*names, tag="v1.2"):
    return {"tagName": tag, "releaseAssets": {"nodes": [
        {"name": n, "downloadUrl": f"https://github.com/ann/tool/releases/download/{tag}/{n}"}
        for n in names]}}


class Listing(unittest.TestCase):
    def test_topic_or_manifest_lists_without_stars_or_release(self):
        for change in ({"repositoryTopics": topics("omarchy-app")},
                       {"manifest0": {"text": ""}}, {"manifest1": {"text": "not = = toml"}}):
            entry = crawler.build_entry(repo(stargazerCount=0, **change))
            self.assertTrue(entry["listed"])
            self.assertEqual(entry["install"], "git clone https://github.com/ann/tool.git")

    def test_general_topic_needs_a_linux_release(self):
        tagged = {"repositoryTopics": topics("omarchy")}
        self.assertIsNone(crawler.build_entry(repo(**tagged)))
        self.assertIsNone(crawler.build_entry(repo(latestRelease=release("tool-macos-arm64.tar.gz"), **tagged)))
        entry = crawler.build_entry(repo(latestRelease=release("tool-linux-x86_64.tar.gz"), **tagged))
        self.assertFalse(entry["listed"])

    def test_themes_plugins_and_forks_stay_out(self):
        shipped = {"latestRelease": release("tool-x86_64.AppImage")}
        self.assertIsNone(crawler.build_entry(repo(repositoryTopics=topics("omarchy", "omarchy-theme"), **shipped)))
        self.assertIsNone(crawler.build_entry(repo(manifest1={"text": 'kind = "plugin"'})))
        self.assertIsNone(crawler.build_entry(repo(manifest0={"text": ""}, isFork=True)))

    def test_own_manifest_wins_over_omastore(self):
        entry = crawler.build_entry(repo(manifest0={"text": 'name = "New"\ncategory = "Games"'},
                                         manifest1={"text": 'name = "Old"'}))
        self.assertEqual((entry["name"], entry["category"]), ("New", "Games"))

    def test_reuploads_are_dropped(self):
        text = 'icon = "i.png"\n[linux.x86_64]\nasset = "tool-{version}.tar.gz"'
        repos = {r["nameWithOwner"]: r for r in (
            repo(manifest1={"text": text}),
            repo(nameWithOwner="bob/copy", stargazerCount=0, manifest1={"text": text}))}
        apps, dropped = crawler.drop_copies([crawler.build_entry(r) for r in repos.values()], repos)
        self.assertEqual([a["id"] for a in apps], ["ann/tool"])
        self.assertEqual(len(dropped), 1)


class Install(unittest.TestCase):
    def install(self, arch="x86_64", manifest=None, **changes):
        return crawler.install_for(repo(**changes), manifest or {}, arch)

    def test_order_of_preference(self):
        files = release("tool-1.2-x86_64.tar.gz", "tool-x86_64.AppImage", "tool-1.2-1-x86_64.pkg.tar.zst",
                        "tool-1.2-1-x86_64.pkg.tar.zst.sig")
        self.assertEqual(self.install(latestRelease=files)[1], "package")
        self.assertEqual(self.install(latestRelease=files, manifest={"install": "yay -S tool"}),
                         ("yay -S tool", "custom"))
        self.assertEqual(self.install(installer={"byteSize": 1})[1], "script")

    def test_declared_asset_and_exec(self):
        manifest = {"linux": {"amd64": {"asset": "tool-{version}.tar.gz", "exec": "tool-{version}/bin/tool"}}}
        command, method = self.install(latestRelease=release("tool-1.2.tar.gz"), manifest=manifest)
        self.assertEqual(method, "archive")
        self.assertTrue(command.endswith("ln -sf ~/.local/opt/tool/tool-1.2/bin/tool ~/.local/bin/tool"))

    def test_exec_cannot_inject_or_escape(self):
        for binary in ("../../x", "a; rm -rf ~", "$(id)"):
            manifest = {"linux": {"x86_64": {"asset": "t.tar.gz", "exec": binary}}}
            command, _ = self.install(latestRelease=release("t.tar.gz"), manifest=manifest)
            self.assertNotIn("ln -sf", command)

    def test_wrong_architecture_is_not_offered(self):
        files = release("tool-x86_64.AppImage")
        self.assertEqual(self.install("aarch64", latestRelease=files)[1], "source")

    def test_commands_that_hide_something_are_refused(self):
        for command in ("yay -S a\nrm -rf ~", "yay -S a\u202e", "yay\u200b -S a", "x" * 501, 7):
            self.assertEqual(crawler.safe_command(command), "")


class RateLimit(unittest.TestCase):
    def test_waiting_is_capped(self):
        def limited(*_, **__):
            raise urllib.error.HTTPError("", 429, "", {"Retry-After": "406"}, io.BytesIO(b"{}"))

        with (mock.patch.dict(os.environ, GITHUB_TOKEN="x"), mock.patch.object(crawler, "waited", 0.0),
              mock.patch("urllib.request.urlopen", limited), mock.patch("time.sleep") as sleep,
              mock.patch("sys.stderr", io.StringIO())):
            with self.assertRaises(crawler.GitHubError):
                crawler.request("/search/code")
        self.assertLessEqual(sum(c.args[0] for c in sleep.call_args_list), crawler.MAX_WAIT)


class Images(unittest.TestCase):
    def test_urls(self):
        raw = "https://raw.githubusercontent.com/ann/tool/HEAD/"
        cases = {
            "./docs/a b.png": raw + "docs/a%20b.png",
            "https://github.com/ann/tool/blob/main/a.png":
                "https://raw.githubusercontent.com/ann/tool/main/a.png",
            "../secret.png": "", "javascript:alert(1)": "", "http://github.com/a.png": "",
            "https://evilgithub.com/a.png": "", "//github.com/a.png": "", "": "",
        }
        for value, expected in cases.items():
            self.assertEqual(crawler.image_url(value, repo()), expected, value)

    def test_readme_skips_badges_and_logos(self):
        text = ('![CI](https://github.com/ann/tool/workflows/ci/badge.png)\n<img src="logo.png">\n'
                '<!-- ![old](old-screenshot.png) -->\n![x](pic.png)\n<img alt="Screenshot" src="a.png">')
        self.assertTrue(crawler.readme_screenshot(repo(readme0={"text": text})).endswith("/HEAD/a.png"))


if __name__ == "__main__":
    unittest.main()
