"""How a tool answers a refusal, so every tool answers one the same way.

A tool returns a string, and an assistant reading it needs the field and the
sentence. A marshmallow `ValidationError` carries neither in that shape — it is a
nested dict keyed by field and by list index, which is right for an API that
answers JSON and wrong for a sentence:

    {'lines': {0: {'account_id': ['Account does not exist']}}}

`flatten_messages` turns that into `lines.0.account_id: Account does not exist`,
so a refusal reads as one line whoever produced it. The services raise the
refusals (`ValidationError` for a payload, `ValueError` for a rule) and this is
only how they are reported (Q-03).
"""


def flatten_messages(messages, path=()):
    """Every message in a `ValidationError`, as one line, prefixed by its field.

    A list index is kept in the path because "line 2 has no account" is a
    different refusal from "line 0 has no account", and dropped from the end
    because a leaf is a message rather than a field name.
    """
    if isinstance(messages, dict):
        parts = (
            flatten_messages(value, path if isinstance(key, int) else (*path, str(key)))
            for key, value in messages.items()
        )
        return '; '.join(part for part in parts if part)
    if isinstance(messages, (list, tuple)):
        return '; '.join(
            part for part in (flatten_messages(value, path) for value in messages) if part
        )
    return f"{'.'.join(path)}: {messages}" if path else str(messages)
