"""Talking to a model: the plumbing behind "Ask a model" and model assistance.

- model.py: the shapes everything above the adapters uses (messages, a request, a
  reply, token counts). No I/O.
- connections.py: a service's address and sign-in, and its models. No I/O, no keys.
- errors.py: what can go wrong, in words.
- http.py: the only module that contacts a model's service.
- adapters/: one module per request format, each turning the shapes into a
  service's own format and back.

Nothing here knows about Canvas, rubrics or grades, and nothing in painter/canvas
knows about this. A model gets no tools and no access to files or Canvas.
"""
