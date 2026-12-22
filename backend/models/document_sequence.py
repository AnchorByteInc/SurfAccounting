"""The counter behind the document numbers the application assigns itself.

An invoice number has to be unique, gapless in the sense that no number is ever
handed out twice, and stable once printed. Reading `max(number) + 1` off the
documents themselves delivers none of that: two creators racing read the same
maximum (the unique constraint then turns the loser into a `400`), and deleting
a document hands its number back to the next one, which is the classic audit
finding — two different documents in the books with the same number.

The counter therefore lives in its own row, is advanced with a single `UPDATE`
so the database serialises concurrent creators, and never moves backwards when a
document is deleted.
"""

from ..extensions import db
from .base import BaseModel


class DocumentSequence(db.Model, BaseModel):
    """The last number handed out for one kind of document (`INV`, …)."""

    __tablename__ = 'document_sequences'
    __table_args__ = (
        db.UniqueConstraint('document_type', name='uq_document_sequence_type'),
    )

    document_type = db.Column(db.String(20), nullable=False)
    last_number = db.Column(db.Integer, nullable=False, default=0)

    @classmethod
    def _pending(cls, document_type):
        """The counter row this flush has already created but not yet written."""
        for obj in db.session.new:
            if isinstance(obj, cls) and obj.document_type == document_type:
                return obj
        return None

    @classmethod
    def next_number(cls, document_type, seed):
        """Advance and return the next number for `document_type`.

        `seed` is a zero-argument callable returning the highest number the
        documents of this kind already carry. It is only called the first time,
        so an installation that predates the counter continues from where its
        numbering had got to instead of colliding with it — and the caller
        supplies it rather than the model, because only the document knows how
        its numbers are formatted.
        """
        pending = cls._pending(document_type)
        if pending is not None:
            # The row is being created by this very flush, so the UPDATE below
            # would not see it yet.
            pending.last_number += 1
            return pending.last_number

        # A single UPDATE both reads and writes the counter: the row lock it
        # takes is what stops two creators from being handed the same number.
        advanced = db.session.execute(
            db.update(cls)
            .where(cls.document_type == document_type)
            .values(last_number=cls.last_number + 1)
        ).rowcount

        if advanced:
            return db.session.execute(
                db.select(cls.last_number).where(cls.document_type == document_type)
            ).scalar_one()

        # First use. The row is written by the flush that is already running, so
        # no nested flush is needed here.
        number = seed() + 1
        db.session.add(cls(document_type=document_type, last_number=number))
        return number

    @classmethod
    def reserve(cls, document_type, number):
        """Make sure `number` is never handed out again.

        A document can arrive already numbered — imported from another system, or
        entered by hand — and the next one created must not be given that number
        a second time. The counter only ever moves forward.
        """
        pending = cls._pending(document_type)
        if pending is not None:
            pending.last_number = max(pending.last_number, number)
            return

        raised = db.session.execute(
            db.update(cls)
            .where(cls.document_type == document_type, cls.last_number < number)
            .values(last_number=number)
        ).rowcount

        if raised:
            return

        # Either the counter already covers `number` or it does not exist yet.
        exists = db.session.execute(
            db.select(cls.id).where(cls.document_type == document_type)
        ).first()
        if exists is None:
            db.session.add(cls(document_type=document_type, last_number=number))

    def __repr__(self):
        return f'<DocumentSequence {self.document_type} {self.last_number}>'
