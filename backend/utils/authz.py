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

from flask import g, has_app_context, jsonify, request

#: Every route in these blueprints is administrator-only.
ADMIN_BLUEPRINTS = frozenset({
    'api_keys',
    'audit',
    'transfer',
})

#: Individually gated endpoints, for blueprints that mix public reads with
#: privileged writes (business settings are read by every page of the SPA).
ADMIN_ENDPOINTS = frozenset({
    # User management.
    'settings.get_users',
    'settings.create_user',
    'settings.update_user',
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
    # Branding is configuration. The screen that uploads it is already behind
    # `meta.requiresAdmin` in the SPA, and the settings row it points at is
    # administrator-only, so the upload that writes that row is too — otherwise
    # a member can replace the business's logo on every document through the
    # API while the UI tells them they may not.
    'settings.upload_logo',
})

#: Methods that never change anything, so a read-only API key may use them.
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})

#: The modules an account may be granted *write* rights on (M-11), with the label
#: the settings screen shows. Reads are never restricted: everyone signed in to an
#: installation sees the whole ledger (that is what one company's bookkeeping
#: means), and the question a permission answers is who may change it.
WRITE_MODULES = {
    'customers': 'Customers',
    'vendors': 'Vendors',
    'items': 'Products & services',
    'invoices': 'Invoices',
    'credit_notes': 'Credit notes',
    'quotes': 'Quotes',
    'bills': 'Bills',
    'purchase_orders': 'Purchase orders',
    'payments': 'Payments',
    'journals': 'Journal entries',
    'accounts': 'Chart of accounts',
    'taxes': 'Tax rates',
    'banking': 'Banking and reconciliation',
    'recurring': 'Recurring documents',
    'dunning': 'Dunning letters',
}

#: Blueprint -> the module a write in it belongs to. A blueprint that is not here
#: is not module-gated: it is either administrator-only (see `ADMIN_BLUEPRINTS`) or
#: it is a report, which writes nothing.
#:
#: A blueprint belongs here as soon as it contains a route that *posts*, even if
#: every other route in it is a read. `reports` and `fx` are otherwise pure reads,
#: but closing a fiscal year and revaluing a foreign balance each post a journal
#: entry, so their one write sits in the `journals` module next to the journal
#: endpoint that writes the same thing. Without that, a member whose journal
#: rights had been revoked was refused at `/api/journal_entries` and accepted at
#: `/api/reports/year-end-close` — the same act through a different door.
BLUEPRINT_MODULES = {
    'accounts': 'accounts',
    'bank_accounts': 'banking',
    'bills': 'bills',
    'credit_notes': 'credit_notes',
    'customers': 'customers',
    'dunning': 'dunning',
    'fx': 'journals',
    'invoices': 'invoices',
    'items': 'items',
    'journals': 'journals',
    'opening_balances': 'journals',
    'payments': 'payments',
    'purchase_orders': 'purchase_orders',
    'quotes': 'quotes',
    'reconciliations': 'banking',
    'recurring': 'recurring',
    'reports': 'journals',
    'taxes': 'taxes',
    'vendors': 'vendors',
}


def module_for(blueprint):
    """The write module `blueprint` belongs to, or `None` when it is not gated."""
    return BLUEPRINT_MODULES.get(blueprint)


def current_user():
    """The account behind the request, or `None` outside one."""
    return getattr(g, 'current_user', None)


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
    admin_refusal = _admin_refusal(endpoint, blueprint)
    if admin_refusal is not None:
        return admin_refusal

    return _module_refusal(blueprint)


def _admin_refusal(endpoint, blueprint):
    """The response for a request that needs an administrator, or `None`."""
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


def _module_refusal(blueprint):
    """The response for a write in a module this account may not write (M-11).

    Applied to the account behind the credential — a JWT or the owner of an API
    key — so a key is never wider than the person who minted it. An administrator
    is never refused, because the role is the wider grant.
    """
    module = module_for(blueprint)
    if module is None:
        return None

    # Only writes are gated; reading a module is what every signed-in person does.
    if request.method in SAFE_METHODS:
        return None

    user = getattr(g, 'current_user', None)
    if user is None or user.can_write(module):
        return None

    label = WRITE_MODULES.get(module, module)
    return jsonify({
        "message": (
            f"Your account may not change {label.lower()}. Ask an administrator to "
            "grant that permission if it is part of your work."
        ),
        "error": "module_forbidden",
        "module": module,
    }), 403


def check_approval_limit(amount, what="this document"):
    """Refuse a commitment above the signed-in account's approval limit (M-11).

    Called from the services that commit money rather than from the routes, so the
    REST API, the MCP tools and a script all obey the same limit. Outside a request
    — a seed, a migration, a CLI import — there is no account to limit, so nothing
    is refused.
    """
    user = getattr(g, 'current_user', None) if has_app_context() else None
    if user is None or amount is None:
        return
    if user.may_commit(amount):
        return

    from .money import money_str

    raise PermissionError(
        f"{what.capitalize()} is {money_str(amount)} and your approval limit is "
        f"{money_str(user.approval_limit_value())}. An administrator has to approve "
        "it."
    )


def require_admin():
    """Raise `PermissionError` unless the caller is an administrator.

    The route-level equivalent of `refusal`, for the few places that need the
    check in the middle of a handler.
    """
    user = getattr(g, 'current_user', None)
    if getattr(g, 'api_key_auth', False) or user is None or not user.is_admin:
        raise PermissionError("Only an administrator can do this.")
