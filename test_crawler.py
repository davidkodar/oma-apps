import io
import os
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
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


class OtherSystems(unittest.TestCase):
    def entry(self, *names, **changes):
        return crawler.build_entry(repo(**{"manifest1": {"text": ""}, "latestRelease": release(*names)} | changes))

    def test_windows_and_mac_only_apps_stay_out(self):
        self.assertIsNone(self.entry("tool-1.2-windows-x64-portable.zip", "tool-1.2-windows-x64.msi", "SHA256SUMS.txt"))
        self.assertIsNone(self.entry("tool.dmg"))

    def test_anything_for_linux_keeps_it(self):
        for name in ("tool-linux-x86_64.tar.gz", "tool_amd64.deb", "tool", "tool-1.2.tar.gz"):
            self.assertIsNotNone(self.entry("tool.msi", name), name)
        self.assertIsNotNone(self.entry())
        self.assertIsNotNone(self.entry("SHA256SUMS.txt"))
        self.assertIsNotNone(self.entry("tool.msi", installer={"id": "x"}))
        self.assertIsNotNone(self.entry("tool.msi", manifest1={"text": 'install = "cargo install tool"'}))


class OutdatedNames(unittest.TestCase):
    manifest = {"linux": {"x86_64": {"asset": "old-{version}-x86_64.tar.gz"},
                          "aarch64": {"asset": "old-{version}-aarch64.tar.gz"}}}

    def pick(self, *names, arch="x86_64"):
        asset, _ = crawler.pick_asset(repo(latestRelease=release(*names)), self.manifest, arch)
        return asset and asset["name"]

    def test_a_package_is_used_when_no_declared_name_exists(self):
        self.assertEqual(self.pick("new-1.2-linux-x86_64.pkg.tar.zst", "new-1.2-linux-x86_64.tar.gz"),
                         "new-1.2-linux-x86_64.pkg.tar.zst")

    def test_but_never_a_guessed_archive_or_a_machine_left_out(self):
        self.assertIsNone(self.pick("plugin-linux-x86_64.tar.gz"))
        self.assertIsNone(self.pick("old-1.2-x86_64.tar.gz", "new-aarch64.AppImage", arch="aarch64"))


class SeveralDownloads(unittest.TestCase):
    def pick(self, *names, name="tool"):
        return crawler.pick_asset(repo(name=name, latestRelease=release(*names)), {}, "x86_64")[0]["name"]

    def test_the_app_wins_over_the_parts_it_runs_on(self):
        self.assertEqual(self.pick("electron-45-linux-x64.tar.zst", "toolkit-1-linux-x64.tar.zst",
                                   "tool-app-1.2-linux-x64.tar.zst", "tool-1.2-linux-x64.tar.zst"),
                         "tool-1.2-linux-x64.tar.zst")
        self.assertEqual(self.pick("qt-linux-x64.tar.gz", "Tool-1.2-linux-x64.tar.gz", name="omarchy-tool"),
                         "Tool-1.2-linux-x64.tar.gz")

    def test_a_package_still_comes_first_and_other_names_still_work(self):
        self.assertEqual(self.pick("tool-linux-x64.tar.gz", "other-1.2-1-x86_64.pkg.tar.zst"),
                         "other-1.2-1-x86_64.pkg.tar.zst")
        self.assertEqual(self.pick("other-linux-x64.tar.gz"), "other-linux-x64.tar.gz")


class Trust(unittest.TestCase):
    shipped = {"latestRelease": release("tool-x86_64.AppImage")}

    def test_new_projects_are_held_back_unless_their_author_lists_them(self):
        now = datetime.now(timezone.utc)
        young, old = ((now - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%SZ") for d in (9, 31))
        found = {"repositoryTopics": topics("omarchy"), "stargazerCount": 7600, **self.shipped}
        self.assertIsNone(crawler.build_entry(repo(createdAt=young, **found)))
        self.assertIsNotNone(crawler.build_entry(repo(createdAt=old, **found)))
        entry = crawler.build_entry(repo(createdAt=young, manifest0={"text": ""}))
        self.assertIn("This project is new", crawler.pages.render(entry))

    def test_self_described_plugins_stay_out(self):
        self.assertIsNone(crawler.build_entry(repo(
            description="Omarchy mail plugin with IMAP", repositoryTopics=topics("omarchy"), **self.shipped)))

    def test_admin_rights_and_scripts_are_pointed_out(self):
        page = lambda **c: crawler.pages.render(crawler.build_entry(repo(manifest0={"text": ""}, **c)))
        self.assertIn("admin rights", page(latestRelease=release("tool-1-1-x86_64.pkg.tar.zst")))
        self.assertIn("runs a script", page(installer={"byteSize": 1}))
        self.assertNotIn("admin rights", page(**self.shipped))


class Install(unittest.TestCase):
    def install(self, arch="x86_64", manifest=None, **changes):
        return crawler.install_for(repo(**changes), manifest or {}, arch)

    def test_order_of_preference(self):
        files = release("tool-1.2-x86_64.tar.gz", "tool-x86_64.AppImage", "tool-1.2-1-x86_64.pkg.tar.zst",
                        "tool-1.2-1-x86_64.pkg.tar.zst.sig")
        self.assertEqual(self.install(latestRelease=files)[1], "package")
        self.assertEqual(self.install(latestRelease=files, manifest={"install": "yay -S tool"}),
                         ("yay -S tool", "custom", ""))
        self.assertEqual(self.install(installer={"byteSize": 1})[1], "script")

    def test_declared_asset_and_exec(self):
        manifest = {"linux": {"amd64": {"asset": "tool-{version}.tar.gz", "exec": "tool-{version}/bin/tool"}}}
        command, method, run = self.install(latestRelease=release("tool-1.2.tar.gz"), manifest=manifest)
        self.assertEqual(method, "archive")
        self.assertTrue(command.endswith("ln -sf ~/.local/opt/tool/tool-1.2/bin/tool ~/.local/bin/tool"))

    def test_exec_cannot_inject_or_escape(self):
        for binary in ("../../x", "a; rm -rf ~", "$(id)"):
            manifest = {"linux": {"x86_64": {"asset": "t.tar.gz", "exec": binary}}}
            command, *_ = self.install(latestRelease=release("t.tar.gz"), manifest=manifest)
            self.assertNotIn("ln -sf", command)

    def test_wrong_architecture_is_not_offered(self):
        files = release("tool-x86_64.AppImage")
        self.assertEqual(self.install("aarch64", latestRelease=files)[1], "source")
        files = release("tool-linux-386.tar.gz", "tool-linux-x86.tar.gz", "tool-linux-amd64.tar.gz")
        self.assertIn("tool-linux-amd64", self.install(latestRelease=files)[0])
        self.assertIn("x86_64", self.install(latestRelease=release("tool-x86_64-linux.tar.gz"))[0])

    def test_commands_that_hide_something_are_refused(self):
        for command in ("yay -S a\nrm -rf ~", "yay -S a\u202e", "yay\u200b -S a", "x" * 501, 7):
            self.assertEqual(crawler.safe_command(command), "")


class Programs(unittest.TestCase):
    def pick(self, repo_name, *files):
        return crawler.pick_program("\n".join(
            f"{mode} u/g 10 2026-01-01 00:00 {path}" for mode, path in files), repo_name)

    def test_finds_the_program(self):
        x, plain = "-rwxr-xr-x", "-rw-r--r--"
        self.assertEqual(self.pick("omarchy-tool", (x, "./t/lib/libx.so.1"), (x, "./t/install.sh"),
                                   (x, "./t/lib/tool"), (x, "./t/bin/tool")), ["t/bin/tool", "tool"])
        self.assertEqual(self.pick("tool", (x, "tool-linux-x86_64"), (x, "helper")), ["tool-linux-x86_64", "tool"])
        self.assertEqual(self.pick("suite", (x, "one")), ["one", "one"])
        self.assertEqual(self.pick("suite", (x, "suite-install")), [])
        self.assertEqual(self.pick("suite", (x, "one"), (x, "two")), [])
        self.assertEqual(self.pick("tool", (plain, "tool"), (x, "../tool"), (x, "a;b/tool")), [])

    def test_packages_needed_from_the_same_release(self):
        files = release("tool-1-1-x86_64.pkg.tar.zst", "tool-view-1-1-x86_64.pkg.tar.zst", "tool-git-1-1-x86_64.pkg.tar.zst")
        main, view, other = files["releaseAssets"]["nodes"]
        needs = crawler.needed_packages("pkgname = tool\ndepend = qt6-base\ndepend = tool-view=1-1\n", [view, other])
        self.assertEqual(needs, [view["downloadUrl"]])
        with mock.patch.dict(crawler.programs, {main["downloadUrl"]: needs}):
            command = crawler.install_for(repo(latestRelease=files), {}, "x86_64")[0]
        self.assertTrue(command.endswith(
            "sudo pacman -U ~/.cache/tool-1-1-x86_64.pkg.tar.zst ~/.cache/tool-view-1-1-x86_64.pkg.tar.zst"))

    def test_archive_is_ready_only_with_a_program(self):
        files = release("tool-linux-x86_64.tar.gz")
        url = files["releaseAssets"]["nodes"][0]["downloadUrl"]
        listed = repo(latestRelease=files, manifest0={"text": ""})
        self.assertFalse(crawler.build_entry(listed)["ready"])
        with mock.patch.dict(crawler.programs, {url: ["bin/git", "git"]}):
            entry = crawler.build_entry(listed)
        self.assertTrue(entry["ready"])
        self.assertEqual(entry["run"], "git-app")  # never shadows the real git


class Pages(unittest.TestCase):
    def test_strangers_text_is_escaped(self):
        nasty = '"><script>alert(1)</script>'
        entry = crawler.build_entry(repo(description=nasty, manifest0={"text": f"name = '{nasty}'\ninstall = '{nasty}'"}))
        self.assertNotIn("<script>alert", crawler.pages.render(entry))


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


class Categories(unittest.TestCase):
    def pick(self, description, *names, manifest=None, name="tool"):
        return crawler.pick_category(repo(name=name, description=description), manifest or {}, list(names))

    def test_the_description_decides(self):
        self.assertEqual(self.pick("Sticky Notes for Omarchy", "omarchy"), "Office")
        self.assertEqual(self.pick("A free photo editor with on-device AI", "ai"), "Graphics")
        self.assertEqual(self.pick("An assistant that uses AI"), "AI")
        self.assertEqual(self.pick("Something else", "vpn"), "Internet")
        self.assertEqual(self.pick("Something else"), "Community")

    def test_author_beats_correction_beats_guess(self):
        with mock.patch.dict(crawler.corrections, crawler.read_corrections("Ann/Tool Games  # why\nbad line here\na/b Nope")):
            self.assertEqual(self.pick("A photo editor"), "Games")
            self.assertEqual(self.pick("A photo editor", manifest={"category": "System"}), "System")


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
        self.assertTrue(crawler.readme_screenshots(repo(readme0={"text": text}))[0].endswith("/HEAD/a.png"))


if __name__ == "__main__":
    unittest.main()
