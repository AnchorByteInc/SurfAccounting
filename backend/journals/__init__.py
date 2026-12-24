"""The general journal API.

Two rules shape this module, both from F-03.

A posting is written as a complete, balanced set of lines. The individual line
endpoints are therefore read-only: adding, editing or deleting one line of a
balanced entry leaves it unbalanced by definition, and the ledger refuses that
everywhere else, so offering it here would only be a way to get a `400` after
half a change. The whole entry is edited through `PUT /api/journal_entries/<id>`,
and a correction to a posting that has already been reported is a *reversal*
(`POST /api/journal_entries/<id>/reverse`), which leaves the original in place.

Entries the ledger derived from a document or a payment belong to that record.
They are read-only here — rewriting one would restate what was reported and would
be overwritten by the next sync — and they carry their own correction path: void
the document, delete the payment.

The CSV import applies the same rules one entry at a time: each entry is its own
savepoint, so a bad row costs that row and nothing else, the accounting period
has to be open, and provenance is the server's to assign rather than the file's.
"""

import csv
import io
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.account import Account
from ..models.journal import JournalEntry, JournalEntryLine
from ..services.journal_service import reverse_journal_entry, validate_journal_entry
from ..utils.authz import check_approval_limit
from ..utils.errors import describe_integrity_error
from ..utils.ledger import SOURCE_MODELS
from ..utils.money import to_decimal
from ..utils.validation import parse_date
from .schemas import (
    journal_entries_schema,
    journal_entry_line_schema,
    journal_entry_lines_schema,
    journal_entry_schema,
)

journals_bp = Blueprint('journals', __name__)

#: Guidance repeated by every endpoint that refuses a line-level change.
WHOLE_ENTRY_GUIDANCE = (
    "A journal entry is posted as a complete, balanced set of lines. Edit the "
    "whole entry with PUT /api/journal_entries/<id>, or reverse it with "
    "POST /api/journal_entries/<id>/reverse and post a corrected entry."
)


def is_ledger_owned(entry):
    """Whether the ledger derived this entry from a document or a payment.

    Those entries are written by `utils.ledger` from the record they belong to,
    so the record is the only thing that may change them: editing or deleting one
    here would restate a reported period and be undone by the next sync.
    """
    return entry.source_module in SOURCE_MODELS


def _refuse_line_change():
    return jsonify({"message": WHOLE_ENTRY_GUIDANCE}), 405


# --- JournalEntry Routes ---

@journals_bp.route('/journal_entries', methods=['POST'])
def create_journal_entry():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        new_entry = journal_entry_schema.load(json_data)
        if not new_entry.transaction_type:
            new_entry.transaction_type = "Journal Entry"
        # Validate balance before save (also enforced by model event)
        validate_journal_entry(new_entry)
        # A manual entry is a commitment of its own; an account with an approval
        # limit may not post one above it (M-11). Reversals are not checked here:
        # undoing something must never need a wider permission than doing it.
        check_approval_limit(new_entry.total_debit(), "journal entry")
        db.session.add(new_entry)
        db.session.commit()
        return journal_entry_schema.jsonify(new_entry), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400


@journals_bp.route('/journal_entries', methods=['GET'])
def get_journal_entries():
    # Filtering
    reference = request.args.get('reference')
    memo = request.args.get('memo')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    query = JournalEntry.query
    if reference:
        query = query.filter(JournalEntry.reference.ilike(f'%{reference}%'))
    if memo:
        query = query.filter(JournalEntry.memo.ilike(f'%{memo}%'))
    if start_date:
        query = query.filter(JournalEntry.date >= start_date)
    if end_date:
        query = query.filter(JournalEntry.date <= end_date)

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)

    if per_page <= 0:
        entries = query.all()
        return jsonify({
            "journal_entries": journal_entries_schema.dump(entries),
            "total": len(entries),
            "pages": 1,
            "current_page": 1,
            "per_page": len(entries)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    entries = pagination.items

    return jsonify({
        "journal_entries": journal_entries_schema.dump(entries),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200


@journals_bp.route('/journal_entries/<int:id>', methods=['GET'])
def get_journal_entry(id):
    entry = db.get_or_404(JournalEntry, id)
    return journal_entry_schema.jsonify(entry), 200


def _replacement_lines(line_payloads):
    """The lines a whole-entry edit puts in place of the entry's own.

    An `id` in the payload is deliberately ignored: the list is the entry's new
    content, not a patch of the old rows, and reusing a row's identity would leave
    the row being deleted and the row being inserted fighting over the same key.
    """
    lines = []
    for line_payload in line_payloads:
        cleaned = {
            key: value
            for key, value in dict(line_payload).items()
            if key not in ('id', 'journal_entry_id')
        }
        lines.append(journal_entry_line_schema.load(cleaned))
    return lines


@journals_bp.route('/journal_entries/<int:id>', methods=['PUT'])
def update_journal_entry(id):
    entry = db.get_or_404(JournalEntry, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    if is_ledger_owned(entry):
        return jsonify({
            "message": (
                f"Journal entry {entry.id} was posted by the ledger from "
                f"{entry.source_module} {entry.source_id} and is read-only. Change "
                "the record it belongs to instead."
            )
        }), 400

    payload = dict(json_data)
    line_payloads = payload.pop('lines', None)

    try:
        updated_entry = journal_entry_schema.load(payload, instance=entry, partial=True)
        if line_payloads is not None:
            # A journal entry is edited as a whole, because no single line of a
            # balanced entry can change on its own. The lines sent therefore
            # replace the ones the entry has, rather than being appended to them.
            updated_entry.lines = _replacement_lines(line_payloads)
        # Validate balance and the accounting period before commit
        validate_journal_entry(updated_entry)
        db.session.commit()
        return journal_entry_schema.jsonify(updated_entry), 200
    except ValidationError as err:
        db.session.rollback()
        return jsonify(err.messages), 400
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400


@journals_bp.route('/journal_entries/<int:id>', methods=['DELETE'])
def delete_journal_entry(id):
    entry = db.get_or_404(JournalEntry, id)

    if is_ledger_owned(entry):
        return jsonify({
            "message": (
                f"Journal entry {entry.id} was posted by the ledger from "
                f"{entry.source_module} {entry.source_id} and cannot be deleted "
                "here. Void the record it belongs to instead."
            )
        }), 400

    db.session.delete(entry)
    db.session.commit()
    return jsonify({"message": "Journal entry deleted"}), 200


@journals_bp.route('/journal_entries/<int:id>/reverse', methods=['POST'])
def reverse_journal_entry_endpoint(id):
    """Post the mirror image of an entry, leaving the original where it is (F-03).

    A posting that has been reported on is not rewritten: a reversal dated in an
    open period takes it back, so both what was reported and what changed remain
    visible. An optional `{"date": "YYYY-MM-DD"}` sets the reversal date; it
    defaults to today.
    """
    entry = db.get_or_404(JournalEntry, id)

    if is_ledger_owned(entry):
        return jsonify({
            "message": (
                f"Journal entry {entry.id} was posted by the ledger from "
                f"{entry.source_module} {entry.source_id}. Void the record it "
                "belongs to instead of reversing its entry."
            )
        }), 400

    payload = request.get_json(silent=True) or {}
    try:
        reversal = reverse_journal_entry(entry, parse_date(payload.get('date'), "Reversal date"))
        db.session.commit()
        return journal_entry_schema.jsonify(reversal), 201
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400


@journals_bp.route('/journal_entries/status', methods=['GET'])
def status():
    return jsonify({"status": "journals blueprint active"}), 200


# --- CSV import ---

#: The optional counterparty columns an imported entry may carry. Provenance
#: (`source_module`/`source_id`) is deliberately not among them: it is what lets
#: the ledger find the entry a document posted, and a file must not be able to
#: claim it (F-21).
_IMPORT_COUNTERPARTY_FIELDS = ('vendor_id', 'customer_id')


class _RowError(ValueError):
    """A problem with one row of the import, reported against that row."""


def _clean(row, key):
    value = row.get(key)
    return value.strip() if isinstance(value, str) else value


def _optional_int(row, key):
    raw = _clean(row, key)
    if raw in (None, ''):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError) as error:
        raise _RowError(f"'{key}' must be a whole number, not {raw!r}") from error


def _amount(row, key):
    raw = _clean(row, key)
    if raw in (None, ''):
        return Decimal('0.00')
    try:
        return to_decimal(raw)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise _RowError(f"'{key}' must be an amount, not {raw!r}") from error


def _parse_import(reader):
    """Split the CSV into entries, each a header row followed by its lines.

    A row carrying a `date` starts a new entry; a row without one adds a line to
    the entry above it. Returns `(entries, errors)` where every error names the
    spreadsheet row it came from, so a rejected row is never a mystery.
    """
    entries = []
    errors = []
    current = None

    for row_number, row in enumerate(reader, start=2):  # row 1 is the header
        if not any((value or '').strip() for value in row.values() if isinstance(value, str)):
            continue

        try:
            if _clean(row, 'date'):
                current = {
                    'row': row_number,
                    'date': _clean(row, 'date'),
                    'reference': _clean(row, 'reference') or None,
                    'memo': _clean(row, 'memo') or None,
                    'transaction_type': _clean(row, 'transaction_type') or 'Journal Entry',
                    'lines': [],
                    'error': None,
                }
                for field in _IMPORT_COUNTERPARTY_FIELDS:
                    current[field] = _optional_int(row, field)
                entries.append(current)
            elif current is None:
                raise _RowError("has no date and does not follow an entry")

            account_code = _clean(row, 'account_code')
            debit = _amount(row, 'debit')
            credit = _amount(row, 'credit')

            if not account_code and debit == 0 and credit == 0:
                continue

            if not account_code:
                raise _RowError("has an amount but no account_code")

            current['lines'].append({
                'row': row_number,
                'account_code': account_code,
                'debit': debit,
                'credit': credit,
                'description': _clean(row, 'description') or None,
            })
        except _RowError as error:
            # A row that could not be read makes the whole entry it belongs to
            # unusable, so it is reported once rather than twice: once for the
            # cell and again for the balance the missing line would break.
            if current is None:
                errors.append({'row': row_number, 'status': 'error', 'message': str(error)})
            elif current['error'] is None:
                current['error'] = f"row {row_number} {error}"

    return entries, errors


def _build_import_entry(data):
    """Turn one parsed entry into a `JournalEntry`, refusing anything invalid."""
    try:
        entry_date = parse_date(data['date'], "Date")
    except ValueError as error:
        raise ValueError(f"Invalid date {data['date']!r}; use YYYY-MM-DD.") from error

    if not data['lines']:
        raise ValueError("the entry has no lines")

    entry = JournalEntry(
        date=entry_date,
        reference=data['reference'],
        memo=data['memo'],
        transaction_type=data['transaction_type'],
        vendor_id=data.get('vendor_id'),
        customer_id=data.get('customer_id'),
    )

    for line_data in data['lines']:
        account = Account.query.filter_by(code=line_data['account_code']).first()
        if account is None:
            raise ValueError(f"account code {line_data['account_code']} not found")

        entry.lines.append(JournalEntryLine(
            account_id=account.id,
            debit=line_data['debit'],
            credit=line_data['credit'],
            description=line_data['description'],
        ))

    # The same rules every other posting path applies, including the closed
    # accounting period the import used to be able to write straight through.
    validate_journal_entry(entry)
    return entry


@journals_bp.route('/journal_entries/bulk-import', methods=['POST'])
def bulk_import_journals():
    """Import a CSV of journal entries, one savepoint per entry (F-21).

    Each entry is committed on its own, so a rejected row costs that row and
    leaves the rest of the file alone; `?dry_run=1` validates and reports without
    writing anything. Provenance is never taken from the file.
    """
    if 'file' not in request.files:
        return jsonify({"message": "No file part"}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({"message": "No selected file"}), 400

    if not file.filename.endswith('.csv'):
        return jsonify({"message": "File must be a CSV"}), 400

    dry_run = request.args.get('dry_run', '').strip().lower() in ('1', 'true', 'yes')

    try:
        content = file.stream.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return jsonify({"message": "The file is not valid UTF-8 text."}), 400

    stream = io.StringIO(content, newline=None)
    reader = csv.DictReader(stream)

    # Normalize headers: lowercase, strip, and replace spaces with underscores
    if reader.fieldnames:
        reader.fieldnames = [f.strip().lower().replace(' ', '_') for f in reader.fieldnames]

    parsed, results = _parse_import(reader)

    imported = 0
    for data in parsed:
        if data['error']:
            results.append({
                'row': data['row'],
                'reference': data['reference'],
                'status': 'error',
                'message': data['error'],
            })
            continue

        try:
            entry = _build_import_entry(data)
        except (ValueError, IntegrityError) as error:
            results.append({
                'row': data['row'],
                'reference': data['reference'],
                'status': 'error',
                'message': str(error),
            })
            continue

        savepoint = db.session.begin_nested()
        try:
            db.session.add(entry)
            # Forces the foreign keys and the model listeners to run inside the
            # savepoint, so a failure undoes this entry and nothing else.
            db.session.flush()
            if dry_run:
                savepoint.rollback()
            else:
                savepoint.commit()
            imported += 1
            results.append({
                'row': data['row'],
                'reference': data['reference'],
                'status': 'valid' if dry_run else 'imported',
                'message': None,
            })
        except (ValueError, IntegrityError) as error:
            savepoint.rollback()
            results.append({
                'row': data['row'],
                'reference': data['reference'],
                'status': 'error',
                'message': str(error),
            })

    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()

    failed = sum(1 for result in results if result['status'] == 'error')
    results.sort(key=lambda result: result['row'])

    verb = "validated" if dry_run else "imported"
    return jsonify({
        "message": f"{verb.capitalize()} {imported} journal entr"
                   f"{'y' if imported == 1 else 'ies'}; {failed} could not be {verb}.",
        "count": imported,
        "failed": failed,
        "dry_run": dry_run,
        "results": results,
        "errors": [
            f"Row {result['row']}: {result['message']}"
            for result in results if result['status'] == 'error'
        ],
    }), 200 if dry_run else 201


# --- JournalEntryLine Routes ---
#
# Lines are read-only on their own. A balanced entry has no single line that can
# be added, changed or removed without unbalancing it, so these three endpoints
# only ever produced a broken ledger; they refuse now and point at the whole
# entry instead (F-03).

@journals_bp.route('/journal_entry_lines', methods=['POST'])
def create_journal_entry_line():
    return _refuse_line_change()


@journals_bp.route('/journal_entry_lines', methods=['GET'])
def get_journal_entry_lines():
    # Filtering
    journal_entry_id = request.args.get('journal_entry_id', type=int)
    account_id = request.args.get('account_id', type=int)
    amount_type = request.args.get('type')  # 'debit' or 'credit'

    query = JournalEntryLine.query
    if journal_entry_id:
        query = query.filter(JournalEntryLine.journal_entry_id == journal_entry_id)
    if account_id:
        query = query.filter(JournalEntryLine.account_id == account_id)
    if amount_type == 'debit':
        query = query.filter(JournalEntryLine.debit > 0)
    if amount_type == 'credit':
        query = query.filter(JournalEntryLine.credit > 0)

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)

    if per_page <= 0:
        lines = query.all()
        return jsonify({
            "journal_entry_lines": journal_entry_lines_schema.dump(lines),
            "total": len(lines),
            "pages": 1,
            "current_page": 1,
            "per_page": len(lines)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    lines = pagination.items

    return jsonify({
        "journal_entry_lines": journal_entry_lines_schema.dump(lines),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200


@journals_bp.route('/journal_entry_lines/<int:id>', methods=['GET'])
def get_journal_entry_line(id):
    line = db.get_or_404(JournalEntryLine, id)
    return journal_entry_line_schema.jsonify(line), 200


@journals_bp.route('/journal_entry_lines/<int:id>', methods=['PUT'])
def update_journal_entry_line(id):
    db.get_or_404(JournalEntryLine, id)
    return _refuse_line_change()


@journals_bp.route('/journal_entry_lines/<int:id>', methods=['DELETE'])
def delete_journal_entry_line(id):
    db.get_or_404(JournalEntryLine, id)
    return _refuse_line_change()
