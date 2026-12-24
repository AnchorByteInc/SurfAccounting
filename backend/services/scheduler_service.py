"""The one run that does everything a day owes (M-21).

Three things in this application are driven by the calendar: a document becomes
overdue when its due date passes, a recurring template owes a draft for each
period that has started, and an invoice nobody has paid is chased. Each of those
is a service of its own — `ageing_service`, `recurring_service`,
`dunning_service` — and this module is the composition of the three in the order
they depend on each other: sweep the statuses, generate the drafts, then send the
letters. A letter is only sent for an invoice the sweep has already marked, and
the drafts a run generates are the ones the next run will find already raised.

**There is no scheduler inside the application, and that is deliberate.** The
application is served by gunicorn with several worker processes, so a timer in the
app would be armed once per worker and would run the job N times: N letters for
one invoice, N drafts for one retainer, N sweeps that agree with each other by
luck. Making it safe would mean a lock, a lease or an election — a scheduler,
written badly, inside the thing it schedules. The supported answer is an explicit
run from cron (`scripts/run_scheduled.py`), which runs once because cron runs it
once, and which is also the run an operator can make by hand, watch and repeat.

Nothing here re-implements the three jobs. What each of them does, what it
refuses, and what it writes live in the service that owns it; this module only
decides the order and puts the three reports in one envelope.
"""

from datetime import date

from ..extensions import db
from . import ageing_service, dunning_service, recurring_service


def run_due(as_of=None, dry_run=False):
    """Do everything that is due on or before `as_of`, in the order it depends on.

    Returns one report:

    * `overdue` — the documents the sweep moved from `approved`/`sent` to
      `overdue`, with how late and how much is left on each;
    * `recurring` — the drafts the templates produced, and the templates that
      produced nothing with the reason (`recurring_service.run_due`'s own report);
    * `dunning` — the reminders that went out, and the invoices that could not be
      chased with the reason (`dunning_service.run_reminders`'s own report);
    * the `as_of` the whole run worked from, and whether it was a dry run.

    `dry_run` writes nothing and sends nothing: the sweep assigns its statuses,
    the templates generate in a savepoint and the reminders are worked out without
    being recorded, and then the whole thing is rolled back — so what it reports is
    what a real run would do, and an operator can look before an unattended run
    writes to the books or to a customer's inbox.
    """
    as_of = as_of or date.today()

    overdue = ageing_service.mark_overdue(as_of)
    recurring = recurring_service.run_due(as_of, dry_run)
    dunning = dunning_service.run_reminders(as_of, dry_run)

    report = {
        'as_of': as_of.isoformat(),
        'dry_run': dry_run,
        'overdue': overdue,
        'recurring': recurring,
        'dunning': dunning,
    }

    if dry_run:
        # The sweep and the reminders are the two parts that write outside their
        # own savepoint, so the dry run is only a dry run once this is done. Same
        # rollback `POST /api/dunning/run` performs.
        db.session.rollback()

    return report
