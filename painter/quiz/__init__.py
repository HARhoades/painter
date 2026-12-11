"""Quiz documents: Painter's own JSON form of a New Quiz (plan phase 9).

No I/O here: storage.quizlib reads and writes the files, services talk to
Canvas. A document is a plain dict so it round-trips through JSON as is:

    {"schema": "painter.quiz/1", "id", "title", "instructions_html",
     "gradebook": {...}, "settings": {...}, "items": [item, ...], "canvas_extra": {}}

An item is {"id", "type", "points", "title", "stem_html", "feedback", "body",
"from_bank", "canvas_extra"}; "body" depends on the type (see quiz.types).
"""
