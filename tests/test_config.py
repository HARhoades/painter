"""Default locations (review finding 8)."""
from pathlib import Path
from types import SimpleNamespace

from painter.config import default_browser_profile


def test_browser_profile_defaults_to_local_app_data_on_windows():
    env = {"LOCALAPPDATA": r"C:\Users\me\AppData\Local",
           "USERPROFILE": r"C:\Users\me"}
    p = default_browser_profile(env, "win32")
    assert p == Path(r"C:\Users\me\AppData\Local") / "painter" / "browser-profile"
    assert "OneDrive" not in str(p)


def test_browser_profile_on_macos_and_linux():
    assert default_browser_profile({"HOME": "/Users/me"}, "darwin") == \
        Path("/Users/me/Library/Application Support/painter/browser-profile")
    assert default_browser_profile({"HOME": "/home/me"}, "linux") == \
        Path("/home/me/.local/state/painter/browser-profile")
    assert default_browser_profile({"HOME": "/home/me", "XDG_STATE_HOME": "/s"}, "linux") == \
        Path("/s/painter/browser-profile")


def test_cli_no_longer_defaults_to_the_working_folder(fake_canvas, run_cli, monkeypatch):
    seen = {}
    monkeypatch.setattr("painter.cli.commands.browser_quiz_uploads",
                        lambda canvas, req, rep: SimpleNamespace(
                            outcome=0, _=seen.setdefault("p", str(req.profile))))
    run_cli("--base-url", "https://canvas.test", "--course", "100",
            "--assignment", "7001", "--browser-uploads")
    assert seen["p"] == str(default_browser_profile())


def test_reporters(capsys):
    from painter.cli.console import ConsoleReporter
    from painter.events import NULL, RecordingReporter
    r = ConsoleReporter()
    r.info("a")
    r.info("b", end="")
    r.warning("c")
    r.progress(1, 2)
    out, err = capsys.readouterr()
    assert (out, err) == ("a\nb", "c\n") and not r.cancelled()
    rec = RecordingReporter(cancel_after=1)
    rec.info("x")
    rec.warning("y")
    assert rec.text() == "x\ny" and rec.text("warning") == "y"
    assert rec.cancelled() is False and rec.cancelled() is True
    NULL.info("ignored")


# ---- a settings file that can't be read ----------------------------------------------
def test_missing_is_not_damaged_but_unreadable_is(tmp_path):
    from painter.config import Settings, read_settings
    f = tmp_path / "settings.json"
    assert read_settings(f) == (Settings(), "")
    for bad in (b"{\"base_url\": ", b"[1]", b"\xff\xfe\x00", b""):
        f.write_bytes(bad)
        assert read_settings(f) == (Settings(), "its contents are damaged")
    f.unlink()
    f.mkdir()                                       # can't be opened as a file
    assert "couldn't be opened" in read_settings(f)[1]


def test_a_damaged_file_is_set_aside_never_over_another(tmp_path):
    from painter.config import set_damaged_aside
    f = tmp_path / "settings.json"
    assert set_damaged_aside(f) is None
    names = []
    for text in ("one", "two"):
        f.write_text(text)
        names.append(set_damaged_aside(f))
    assert [p.read_text() for p in names] == ["one", "two"] and not f.exists()
    assert names[0].name.startswith("settings.damaged-20")


def test_a_folder_inside_the_source_is_noticed(tmp_path):
    from painter.config import in_source_folder, project_root
    assert in_source_folder(project_root() / "submissions") and in_source_folder(project_root())
    assert not in_source_folder(tmp_path) and not in_source_folder("")
    assert not in_source_folder(project_root().parent / "Quizzes")
