"""Which MCP tools write, and therefore need a key that may (S-08).

The server card describes this server as an assistant for querying the books,
but the tool list also contains create/update/delete/approve/void operations that
change the ledger. An API key minted for read-only assistance could approve, void
and pay invoices — the same hole as an unscoped REST key, seen from the other
end of the same key.

The split is expressed here rather than inferred from a tool's name, because a
name is not a permission: `mark_invoice_as_paid` reads like a status change and
is a payment. Every tool has to appear in one of these two sets, and
`mcp_server/tests/test_scopes.py` asserts that, so a tool added later cannot
silently default to "allowed".
"""

#: Tools that change something. A key without the `write` scope is refused.
WRITE_TOOLS = frozenset({
    # Invoices
    'create_invoice',
    'update_invoice',
    'delete_invoice',
    'approve_invoice',
    'send_invoice',
    'mark_invoice_paid',
    'void_invoice',
    # Bills
    'create_bill',
    'update_bill',
    'delete_bill',
    'approve_bill',
    'void_bill',
    # Customers and vendors
    'create_customer',
    'update_customer',
    'delete_customer',
    'create_vendor',
    'update_vendor',
    'delete_vendor',
    # Items
    'create_item',
    'update_item',
    'delete_item',
    # Payments
    'create_customer_payment',
    'create_vendor_payment',
    'mark_invoice_as_paid',
    'mark_bill_as_paid',
    'apply_payment_to_invoice',
    'apply_vendor_payment_to_bill',
})

#: Tools that only read. Everything an assistant needs to answer a question.
READ_TOOLS = frozenset({
    'get_taxes',
    'get_chart_of_accounts',
    'search_accounts',
    'get_bills',
    'get_bill',
    'get_unpaid_bills',
    'get_customers',
    'get_customer',
    'get_vendors',
    'get_vendor',
    'get_items',
    'get_item',
    'get_invoices',
    'get_invoice',
    'get_unpaid_invoices',
    # The statements and the ledger detail behind them. Every one of them is a
    # GET on the REST API, so a read-only key is exactly the credential a question
    # about the books needs.
    'get_balance_sheet',
    'get_income_statement',
    'get_profit_loss',
    'get_cash_flow',
    'get_trial_balance',
    'get_general_ledger',
    'get_tax_return',
    'get_ar_aging',
    'get_ap_aging',
    'get_customer_statement',
    'get_vendor_statement',
    'get_integrity_check',
    'get_dashboard',
    # The payment registers, as opposed to recording a payment.
    'get_payments',
    'get_payment',
    'get_vendor_payments',
    'get_vendor_payment',
    'health_check',
    'ping',
})


def tool_requires_write(tool_name):
    """Whether calling `tool_name` needs the `write` scope.

    Unknown names are treated as writes. A tool that is not listed here is a tool
    nobody classified, and the safe answer to "may this read-only key call it?"
    is no.
    """
    return tool_name not in READ_TOOLS
