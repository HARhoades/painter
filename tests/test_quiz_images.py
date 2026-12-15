"""Images in question text, choices, feedback and instructions."""
from painter.quiz.document import new_quiz
from painter.quiz.items import item_to_canvas, new_item
from painter.quiz.media import html_in, images_in, is_local
from painter.quiz.types._shared import html_empty
from painter.quiz.validate import blocking, check_quiz
from painter.services.quiz_authoring import check_drafts, media_checker
from painter.storage.quizlib import QuizLibrary, add_media, save_quiz

IMG = '<p>Who is this? <img src="media/yorick.png" alt="A skull held in a hand"></p>'


def draft(tmp_path):
    q = new_quiz("Act 5")
    item = new_item("choice")
    item["stem_html"] = IMG
    item["body"]["choices"][0]["html"] = '<img src="media/yorick.png" alt="">'
    for n, c in enumerate(item["body"]["choices"][1:], start=2):
        c["html"] = f"<p>Answer {n}</p>"
    q["items"] = [item]
    folder = QuizLibrary(tmp_path).create("Act 5", q)
    return folder, q, item


def test_finding_images():
    assert images_in(IMG) == [{"src": "media/yorick.png", "alt": "A skull held in a hand"}]
    assert images_in("<p>none</p>") == []
    assert is_local("media/a.png") and not is_local("https://canvas/x.png")
    found = list(html_in({"stem_html": IMG, "body": {"choices": [{"html": IMG}]},
                          "canvas_extra": {"x": IMG}}))
    assert [w for w, _ in found] == ["stem_html", "body.choices.html"]
    assert not html_empty('<p><img src="media/a.png" alt="x"></p>')


def test_images_are_checked(tmp_path):
    folder, q, item = draft(tmp_path)
    exists = media_checker(folder)
    found = check_quiz(q, exists)
    missing = [p for p in blocking(found) if "isn't in the draft's media folder" in p.message]
    assert {p.where for p in missing} == {"stem_html", "choices"}
    soft = [p.message for p in found if not p.blocking]
    assert any("yorick.png has no alt text" in m for m in soft)          # the choice's
    assert any("1 image(s) from the draft's media folder will be uploaded" in m for m in soft)
    src = tmp_path / "yorick.png"
    src.write_bytes(b"\x89PNG fake")
    assert add_media(folder, src) == "media/yorick.png"
    assert add_media(folder, src) == "media/yorick.png"                  # same file: reused
    other = tmp_path / "other" / "yorick.png"
    other.parent.mkdir()
    other.write_bytes(b"different")
    assert add_media(folder, other) == "media/yorick-2.png"
    assert not [p for p in blocking(check_quiz(q, exists)) if "media folder" in p.message]
    save_quiz(folder, q)
    (c,) = check_drafts([folder])
    assert not [p for p in c.blocking if "media folder" in p.message]
    item["stem_html"] = '<p><img src="C:/Users/me/yorick.png" alt="x"></p>'
    assert any("isn't in the draft's media folder or on the web" in p.message
               for p in blocking(check_quiz(q)))


def test_images_go_to_canvas_in_the_html_as_written(tmp_path):
    _, q, item = draft(tmp_path)
    entry = item_to_canvas(item)["entry"]
    assert entry["item_body"] == IMG                     # the push swaps src for the upload
    instr = q["instructions_html"] = '<p><img src="https://canvas/files/9/preview" alt="Map"></p>'
    assert not [p for p in check_quiz(q) if "instructions" in p.where and p.blocking]
    assert instr
