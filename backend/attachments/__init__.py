"""Supporting documents filed against invoices and bills (M-06).

An invoice or a bill is the accounting record; the receipt, the signed delivery
note or the contract behind it is the evidence. This module is where that
evidence is filed and served, and it deliberately sits beside the documents
rather than inside them: attaching a receipt does not change a single figure, so
a posted document may still be given one and a member may add or remove one
without an administrator.

The upload rules are the ones `settings.upload_logo` uses for a branding image,
for the same reason. The extension says which format the client claims the file
is and the first bytes say whether it is one — a script stored under `receipt.png`
would otherwise be served back from the application's own origin under an image
content type. Nothing the client puts in `Content-Type` is trusted; the stored
mimetype comes from the table below.
"""

import hashlib
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file

from ..extensions import db
from ..models.attachment import DocumentAttachment
from ..models.bill import Bill
from ..models.invoice import Invoice
from .schemas import attachment_schema, attachments_schema

attachments_bp = Blueprint('attachments', __name__)

#: The formats a supporting document may be in, with the content type it is stored
#: and served back as.
ALLOWED_ATTACHMENT_TYPES = {
    'pdf': 'application/pdf',
    'png': 'image/png',
    'jpg': 'image/jpeg',
    'jpeg': 'image/jpeg',
    'gif': 'image/gif',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'zip': 'application/zip',
    'csv': 'text/csv',
    'txt': 'text/plain',
}

#: What the first bytes of each accepted format look like. A format with no
#: signature at all is in `TEXT_EXTENSIONS` instead: text is recognised by being
#: text, which is what tells it apart from a binary file that was renamed.
ATTACHMENT_SIGNATURES = {
    'pdf': (b'%PDF',),
    'png': (b'\x89PNG\r\n\x1a\n',),
    'jpg': (b'\xff\xd8\xff',),
    'jpeg': (b'\xff\xd8\xff',),
    'gif': (b'GIF87a', b'GIF89a'),
    'xlsx': (b'PK\x03\x04',),
    'docx': (b'PK\x03\x04',),
    'zip': (b'PK\x03\x04',),
}

#: Extensions whose contents are text: valid UTF-8 with no NUL byte.
TEXT_EXTENSIONS = ('csv', 'txt')

#: Supporting documents are kept in the database next to the rows they belong to,
#: so they are capped well below the 16MB request limit.
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024


def accepted_kinds():
    """The accepted kinds, as a sentence: "PDF, PNG, ... or TXT"."""
    kinds = []
    for extension in ALLOWED_ATTACHMENT_TYPES:
        kind = 'JPEG' if extension in ('jpg', 'jpeg') else extension.upper()
        if kind not in kinds:
            kinds.append(kind)
    return ', '.join(kinds[:-1]) + f' or {kinds[-1]}'


def attachment_mimetype(filename, data=None):
    """Return the mimetype to store `filename` under, or None.

    Without `data` this only asks whether the extension is one the application
    accepts; with it, the bytes also have to be the format the extension claims,
    which is the check that makes the extension a claim the application verified
    rather than one it repeated.
    """
    if not filename or '.' not in filename:
        return None

    extension = filename.rsplit('.', 1)[1].lower()
    mimetype = ALLOWED_ATTACHMENT_TYPES.get(extension)
    if mimetype is None:
        return None

    if data is None:
        return mimetype

    if extension in TEXT_EXTENSIONS:
        return mimetype if _is_text(data) else None

    signatures = ATTACHMENT_SIGNATURES.get(extension, ())
    if any(data.startswith(signature) for signature in signatures):
        return mimetype
    return None


def _is_text(data):
    """Whether `data` is UTF-8 text, which is what `csv` and `txt` are."""
    if b'\x00' in data:
        return False
    try:
        data.decode('utf-8')
    except UnicodeDecodeError:
        return False
    return True


def _safe_filename(filename):
    """The bare name of the uploaded file, at most 255 characters.

    A client may send a path (`../../etc/passwd`), a name longer than the column
    that stores it, or control characters that would break the header the download
    is served under — and the name is used again as the download's filename, so it
    is reduced here rather than at the point where it is written into a header.
    """
    name = str(filename or '').replace('\\', '/').rsplit('/', 1)[-1]
    name = ''.join(character for character in name if character.isprintable()).strip()
    return (name or 'attachment')[:255]


@attachments_bp.route('/attachments/status', methods=['GET'])
def status():
    return jsonify({"status": "attachments blueprint active"}), 200


@attachments_bp.route('/invoices/<int:id>/attachments', methods=['GET'])
def list_invoice_attachments(id):
    """The files filed against an invoice, without their bytes."""
    invoice = db.get_or_404(Invoice, id)
    return _listing(invoice_id=invoice.id)


@attachments_bp.route('/invoices/<int:id>/attachments', methods=['POST'])
def upload_invoice_attachment(id):
    """File a supporting document against an invoice.

    Allowed on a posted invoice: a receipt that arrives after the document was
    approved is still the evidence for it, and attaching one changes no figure.
    """
    invoice = db.get_or_404(Invoice, id)
    return _store(invoice_id=invoice.id)


@attachments_bp.route('/bills/<int:id>/attachments', methods=['GET'])
def list_bill_attachments(id):
    """The files filed against a bill, without their bytes."""
    bill = db.get_or_404(Bill, id)
    return _listing(bill_id=bill.id)


@attachments_bp.route('/bills/<int:id>/attachments', methods=['POST'])
def upload_bill_attachment(id):
    """File a supporting document against a bill."""
    bill = db.get_or_404(Bill, id)
    return _store(bill_id=bill.id)


@attachments_bp.route('/attachments/<int:id>', methods=['GET'])
def download_attachment(id):
    """Serve the stored bytes under the name the file was uploaded as."""
    attachment = db.get_or_404(DocumentAttachment, id)
    return send_file(
        BytesIO(attachment.data),
        mimetype=attachment.mimetype,
        as_attachment=True,
        download_name=attachment.filename,
    )


@attachments_bp.route('/attachments/<int:id>', methods=['DELETE'])
def delete_attachment(id):
    """Remove a supporting document.

    The bytes go with the row, which is why removing a file needs no confirmation
    beyond the delete itself — and why the caller cannot leave a dangling row
    behind by deleting the document instead.
    """
    attachment = db.get_or_404(DocumentAttachment, id)
    db.session.delete(attachment)
    db.session.commit()
    return jsonify({"message": "Attachment deleted"}), 200


def _listing(**parent):
    """`{"attachments": [...], "total": n}` for one document's files.

    Not paginated (Q-01): the list is the files filed against *one* invoice or
    bill, so its length is what somebody attached to that document, and the
    parent is a path parameter rather than a filter that could be widened.
    """
    attachments = DocumentAttachment.query.filter_by(**parent).order_by(
        DocumentAttachment.id
    ).all()
    return jsonify({
        "attachments": attachments_schema.dump(attachments),
        "total": len(attachments),
    }), 200


def _store(**parent):
    """Validate the uploaded file and file it against `parent`."""
    if 'file' not in request.files:
        return jsonify({"message": "No file part"}), 400

    upload = request.files['file']
    if upload.filename == '':
        return jsonify({"message": "No selected file"}), 400

    if attachment_mimetype(upload.filename) is None:
        return jsonify({
            "message": f"File type not allowed. Attach a {accepted_kinds()}."
        }), 400

    data = upload.read()
    if not data:
        return jsonify({"message": "The uploaded file is empty"}), 400
    if len(data) > MAX_ATTACHMENT_BYTES:
        return jsonify({
            "message": (
                "An attachment must be "
                f"{MAX_ATTACHMENT_BYTES // (1024 * 1024)}MB or smaller"
            )
        }), 413

    mimetype = attachment_mimetype(upload.filename, data)
    if mimetype is None:
        return jsonify({
            "message": "That file is not the kind its name says it is."
        }), 400

    attachment = DocumentAttachment(
        filename=_safe_filename(upload.filename),
        mimetype=mimetype,
        size=len(data),
        # The hash is what lets an identical file be recognised later, and what a
        # download can be cached against without reading the bytes.
        checksum=hashlib.sha256(data).hexdigest(),
        data=data,
        **parent,
    )
    db.session.add(attachment)
    db.session.commit()
    return attachment_schema.jsonify(attachment), 201
