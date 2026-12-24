"""How a supporting document leaves the API (M-06).

The bytes are deliberately not part of it. A listing is metadata — a name, a
type, a size and a hash — and the download has its own URL, so listing an
invoice's files never pulls a megabyte per receipt through a JSON response.
"""

from marshmallow import fields

from ..extensions import ma
from ..models.attachment import DocumentAttachment


class AttachmentSchema(ma.SQLAlchemyAutoSchema):
    """One attached file, as the API lists it."""

    #: Where the stored bytes are served from, so a client does not have to build
    #: the URL itself.
    url = fields.Method('get_url')
    #: Set by the upload from the document the file was posted against.
    invoice_id = fields.Integer(dump_only=True)
    bill_id = fields.Integer(dump_only=True)
    size = fields.Integer(dump_only=True)
    checksum = fields.String(dump_only=True)
    created_at = fields.DateTime(dump_only=True)

    class Meta:
        model = DocumentAttachment
        include_fk = True
        # `data` is the file itself, and `updated_*` describes an edit an
        # attachment never has: it is uploaded once and then deleted.
        exclude = ('data', 'updated_at', 'updated_by')

    def get_url(self, attachment):
        """The download path, so a client never has to assemble one itself."""
        return f"/api/attachments/{attachment.id}"


attachment_schema = AttachmentSchema()
attachments_schema = AttachmentSchema(many=True)
