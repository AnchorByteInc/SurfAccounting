"""Importing a CSV upload one row at a time, so a bad row costs that row (Q-02).

Four endpoints import a CSV — customers, vendors, products & services and the
chart of accounts — and each of them had grown its own copy of the same shape:
check the upload, decode it, normalise the header row, then build a record per
row. The copies had drifted in the two ways that matter. Two of them answered a
failed row with `str(exception)`, which is how a database message naming a table
and a constraint reached a browser (S-14); and every one of them put the whole
file in a single transaction, so a duplicate on row 400 undid rows 1 to 399.

What the four share is the shape, not the fields, so the shape lives here and
each module supplies a handler that knows what its own columns mean:

* a handler raises `ValueError` (or marshmallow's `ValidationError`) for a row it
  will not accept, and the sentence it raises with is what the caller reads;
* each accepted row is written inside its own savepoint, so a constraint that
  refuses one row does not take the rest of the file with it;
* anything else a handler raises is a bug: the traceback goes to the log and the
  caller is told the row could not be imported, with no internals in the answer.
"""

import csv
import io

from flask import current_app, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from .errors import describe_integrity_error

#: What a caller is told when the whole import failed. The reason stays in the
#: log: a CSV is processed by a person who cannot act on a database message, and
#: an internal one is not theirs to read (S-14).
IMPORT_FAILED_MESSAGE = (
    "The file could not be processed. Check the rows it lists and try again."
)


class CsvUploadRefused(ValueError):
    """An upload that cannot be read at all, with the status it deserves."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def import_uploaded_csv(handler, label):
    """Import the CSV uploaded as `file`, returning `(count, errors)`.

    `handler(row)` turns one CSV row into a record or raises. `label` names the
    import in the log line, so a failure in one importer is distinguishable from
    a failure in another without a stack trace to read first.

    Raises `CsvUploadRefused` when there is no usable upload — the caller answers
    with `str(refusal)` and `refusal.status` — and re-raises an unexpected
    failure after rolling back and logging it, so the route can answer with
    `IMPORT_FAILED_MESSAGE`.
    """
    try:
        rows = _uploaded_rows()
        return _import_rows(rows, handler)
    except CsvUploadRefused:
        raise
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not process the %s", label)
        raise


def _uploaded_rows():
    """The CSV rows of the uploaded file, with its header row normalised."""
    if 'file' not in request.files:
        raise CsvUploadRefused("No file part")

    upload = request.files['file']
    if upload.filename == '':
        raise CsvUploadRefused("No selected file")
    if not upload.filename.endswith('.csv'):
        raise CsvUploadRefused("File must be a CSV")

    try:
        content = upload.stream.read().decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise CsvUploadRefused("The file is not valid UTF-8 text.") from error

    reader = csv.DictReader(io.StringIO(content, newline=None))

    # Normalize headers: lowercase, strip, and replace spaces with underscores
    if reader.fieldnames:
        reader.fieldnames = [f.strip().lower().replace(' ', '_') for f in reader.fieldnames]

    return reader


def _import_rows(rows, handler):
    """Hand every row to `handler`, one savepoint each, and count what worked."""
    count = 0
    errors = []

    for number, row in enumerate(rows, start=2):  # row 1 is the header
        try:
            record = handler(row)
        except (ValueError, ValidationError) as error:
            errors.append(f"Row {number}: {_describe(error)}")
            continue
        except Exception:
            # A bug rather than a bad row. The row is still reported so the
            # caller knows which one to look at, but what happened to it is a
            # traceback in the log and a sentence here (S-14).
            current_app.logger.exception("Unexpected failure importing CSV row %s", number)
            errors.append(f"Row {number}: this row could not be imported.")
            continue

        savepoint = db.session.begin_nested()
        try:
            db.session.add(record)
            db.session.flush()
            savepoint.commit()
            count += 1
        except IntegrityError as error:
            savepoint.rollback()
            errors.append(f"Row {number}: {_describe(error)}")

    db.session.commit()
    return count, errors


def _describe(error):
    """A one-line description of a per-row failure, naming no internals."""
    if isinstance(error, ValidationError):
        return "; ".join(
            f"{field}: {_messages(messages)}" for field, messages in error.messages.items()
        )
    if isinstance(error, IntegrityError):
        return describe_integrity_error(error)
    return str(error)


def _messages(messages):
    """A marshmallow field's messages as one line, however they are nested."""
    if isinstance(messages, list):
        return ' '.join(str(message) for message in messages)
    if isinstance(messages, dict):
        return '; '.join(f"{key}: {_messages(value)}" for key, value in messages.items())
    return str(messages)
