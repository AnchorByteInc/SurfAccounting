"""Supporting documents kept with the document they belong to.

An invoice or a bill is the accounting record; the receipt, the signed delivery
note or the contract behind it is the evidence. Most jurisdictions expect the
evidence to be retained with the record, so an installation that can only print a
PDF of its own making is missing half of what an auditor asks for.

The bytes live in the database rather than on disk, for the same reason the
branding logos do (see `models.logo`): everything the deployment has to persist
is then already in the one file it backs up, and the read-only container needs no
writable volume next to the database.

`invoice_id` and `bill_id` are mutually exclusive and one of them is required: an
attachment belongs to exactly one document, which is what makes "delete this
invoice's attachments" a cascade rather than a search.
"""

from ..extensions import db
from ..utils.audit import AuthoredMixin
from .base import BaseModel


class DocumentAttachment(AuthoredMixin, db.Model, BaseModel):
    """One uploaded file, attached to one invoice or one bill."""

    __tablename__ = 'document_attachments'
    __table_args__ = (
        db.CheckConstraint(
            '(invoice_id IS NOT NULL AND bill_id IS NULL)'
            ' OR (invoice_id IS NULL AND bill_id IS NOT NULL)',
            name='check_attachment_has_one_parent',
        ),
    )

    invoice_id = db.Column(
        db.Integer, db.ForeignKey('invoices.id'), nullable=True, index=True
    )
    bill_id = db.Column(db.Integer, db.ForeignKey('bills.id'), nullable=True, index=True)
    #: The name the file was uploaded under, kept for the download.
    filename = db.Column(db.String(255), nullable=False)
    mimetype = db.Column(db.String(100), nullable=False)
    #: Size in bytes, so a listing can show it without loading the file.
    size = db.Column(db.Integer, nullable=False, default=0)
    #: SHA-256 of `data`, so an identical file can be recognised and the download
    #: can be cached under a name that changes when the content does.
    checksum = db.Column(db.String(64), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)

    # Relationships
    invoice = db.relationship('Invoice', backref=db.backref(
        'attachments', cascade='all, delete-orphan'
    ))
    bill = db.relationship('Bill', backref=db.backref(
        'attachments', cascade='all, delete-orphan'
    ))

    def document(self):
        """The invoice or bill this attachment belongs to."""
        return self.invoice if self.invoice_id is not None else self.bill

    def __repr__(self):
        return f'<DocumentAttachment {self.id} {self.filename}>'
