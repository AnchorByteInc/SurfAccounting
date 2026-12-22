"""Schema fields for optional values.

An HTML form has no way to say "no value": a cleared input submits `""`, and the
SPA's forms send every field whether it was filled in or not. Marshmallow only
skips validators for a *missing* key, so `""` reaches the validators and an
optional `fields.Email` rejects it with "Not a valid email address." even though
the caller simply left the field empty.

`OptionalString` and `OptionalEmail` treat a blank string as "not provided" and
load it as `None`, which is what the nullable columns store. Anything else is
deserialized and validated exactly as before, so a malformed value is still
rejected.
"""

from marshmallow import fields


class BlankAsNoneMixin:
    """Deserialize a blank string to `None` instead of validating it.

    Mix in *before* the marshmallow field class so `super()` reaches the field's
    own ``deserialize`` for every non-blank value.
    """

    def __init__(self, *args, **kwargs):
        # The value may become `None`, so the field must accept it.
        kwargs.setdefault('allow_none', True)
        super().__init__(*args, **kwargs)

    def deserialize(self, value, attr=None, data=None, **kwargs):
        # Normalized before `super()` so `allow_none` short-circuits the field's
        # own deserializer *and* its validators, which assume a real value.
        if isinstance(value, str) and not value.strip():
            value = None
        return super().deserialize(value, attr, data, **kwargs)


class OptionalString(BlankAsNoneMixin, fields.String):
    """A string field where a blank value means "not provided"."""


class OptionalEmail(BlankAsNoneMixin, fields.Email):
    """An email field where a blank value means "not provided"."""
