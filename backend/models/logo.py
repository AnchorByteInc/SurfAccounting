from ..extensions import db
from .base import BaseModel

# The branding slots the UI exposes. Keeping the set closed means the table
# holds at most one row per slot, so replacing a logo overwrites the previous
# bytes instead of accumulating files that nothing references.
LOGO_KINDS = ('app', 'invoice')


class Logo(db.Model, BaseModel):
    """
    A branding image stored as bytes in the database.

    Logos live in the database rather than on disk so the application needs no
    writable volume next to the SQLite database: everything the deployment has
    to persist is already in one file.
    """
    __tablename__ = 'logos'

    kind = db.Column(db.String(20), nullable=False, unique=True)
    filename = db.Column(db.String(255))
    mimetype = db.Column(db.String(100), nullable=False)
    # SHA-256 of ``data``: doubles as the ETag and as the cache-busting version
    # in ``url``, so browsers pick up a new image as soon as it is replaced.
    checksum = db.Column(db.String(64), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)

    @property
    def url(self):
        """Public URL that serves this logo (see ``settings.get_logo``)."""
        return f"/api/settings/logo/{self.kind}?v={self.checksum[:12]}"

    def __repr__(self):
        return f'<Logo {self.kind}>'
