"""Who may do what (S-02).

`is_admin` existed on `User` and was never consulted: any authenticated user —
or any API key — could create other users *including administrators*, mint and
revoke API keys, and rewrite settings. There was no authorisation model at all,
only an authentication one.

The model is deliberately small, because a bookkeeping application does not have
many kinds of user: a **member** does the bookkeeping (customers, invoices,
bills, payments, journals, reports) and an **administrator** additionally decides
*who* may use the installation and what it is configured as. That is the split
below, expressed as data rather than as a decorator on each route, so a new route
in one of these blueprints inherits the rule instead of silently escaping it.

Two rules apply on top of it:

* An administrator is a *person*. Changing users, API keys, settings, accounting
  periods or the data snapshot is refused for an API key even when the key was
  minted by an administrator, because a credential an integration holds is not
  somebody taking responsibility for the change.
* A disabled account is refused everywhere, not only at sign-in (S-06) — that is
  enforced in `app.py`, which is also where these rules are applied.
"""

from flask import g, jsonify

#: Every route in these blueprints is administrator-only.
ADMIN_BLUEPRINTS = frozenset({
    'api_keys',
    'transfer',
})

#: Individually gated endpoints, for blueprints that mix public reads with
#: privileged writes (business settings are read by every page of the SPA).
ADMIN_ENDPOINTS = frozenset({
    # User management.
    'settings.get_users',
    'settings.create_user',
    'settings.delete_user',
    # Configuration writes.
    'settings.create_settings',
    'settings.update_settings',
    'settings.delete_settings',
    # The period lock is what makes a closed month closed.
    'accounting_periods.create_accounting_period',
    'accounting_periods.close_accounting_period',
    'accounting_periods.reopen_accounting_period',
    'accounting_periods.delete_accounting_period',
})

#: Methods that never change anything, so a read-only API key may use them.
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})


def is_admin_only(endpoint, blueprint):
    """Whether `endpoint` requires an administrator."""
    if endpoint is None:
        return False
    return blueprint in ADMIN_BLUEPRINTS or endpoint in ADMIN_ENDPOINTS


def refusal(endpoint, blueprint):
    """The response for a request that may not do this, or `None`.

    Returns `None` when the request is allowed, so a caller reads as
    `return refusal(...) or do_the_work()`.
    """
    if not is_admin_only(endpoint, blueprint):
        return None

    if getattr(g, 'api_key_auth', False):
        return jsonify({
            "message": (
                "This needs a signed-in administrator, not an API key. Sign in to "
                "the application and try again."
            ),
            "error": "admin_session_required",
        }), 403

    user = getattr(g, 'current_user', None)
    if user is None:
        return jsonify({"message": "Authentication is required."}), 401

    if not user.is_admin:
        return jsonify({
            "message": "Only an administrator can do this.",
            "error": "admin_required",
        }), 403

    return None


def require_admin():
    """Raise `PermissionError` unless the caller is an administrator.

    The route-level equivalent of `refusal`, for the few places that need the
    check in the middle of a handler.
    """
    user = getattr(g, 'current_user', None)
    if getattr(g, 'api_key_auth', False) or user is None or not user.is_admin:
        raise PermissionError("Only an administrator can do this.")
