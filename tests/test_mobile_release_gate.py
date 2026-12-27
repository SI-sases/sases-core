import zipfile

from scripts.mobile_release_gate import parse_badging, read_apk_entries


def _make_zip(path, names):
    with zipfile.ZipFile(path, "w") as zf:
        for name in names:
            zf.writestr(name, b"x")


def test_shell_apk_is_rejected(tmp_path):
    apk = tmp_path / "shell.apk"
    _make_zip(apk, ["AndroidManifest.xml", "classes.dex", "assets/public/index.html", "lib/arm64-v8a/libfoo.so"])
    result = read_apk_entries(apk)
    assert result["ok"] is False
    assert any("too small" in e for e in result["errors"])
    assert any("bundled Python" in e for e in result["errors"])
    assert any("chaquopy" in e for e in result["errors"])


def test_full_local_apk_entries_are_accepted_when_size_override(monkeypatch, tmp_path):
    apk = tmp_path / "full.apk"
    names = [
        "lib/arm64-v8a/libpython3.13.so",
        "lib/arm64-v8a/libpython3.so",
        "assets/chaquopy/bootstrap-native/arm64-v8a/math.so",
        "assets/www/static/app.html",
        "assets/www/static/node_editor.html",
    ]
    _make_zip(apk, names)
    monkeypatch.setattr("scripts.mobile_release_gate.MIN_FULL_APK_BYTES", 1)
    result = read_apk_entries(apk)
    assert result["ok"] is True
    assert result["python_lib_count"] == 2


def test_single_local_launcher_is_required():
    good = parse_badging(
        "package: name='com.sases.mobile' versionCode='23' versionName='1.22'\n"
        "launchable-activity: name='com.sases.mobile.LocalFullActivity' label='SASES'\n"
    )
    assert good["ok"] is True
    assert good["launchers"] == ["com.sases.mobile.LocalFullActivity"]

    shell = parse_badging(
        "package: name='com.sases.mobile' versionCode='23' versionName='1.22'\n"
        "launchable-activity: name='com.sases.mobile.MainActivity' label='SASES'\n"
    )
    assert shell["ok"] is False
    assert any("launcher is" in e for e in shell["errors"])

    two = parse_badging(
        "package: name='com.sases.mobile' versionCode='23' versionName='1.22'\n"
        "launchable-activity: name='com.sases.mobile.LocalFullActivity' label='SASES'\n"
        "launchable-activity: name='com.sases.mobile.MainActivity' label='SASES Remote'\n"
    )
    assert two["ok"] is False
    assert any("exactly one launcher" in e for e in two["errors"])
