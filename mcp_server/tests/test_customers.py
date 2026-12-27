import pytest
from pydantic import ValidationError as PydanticValidationError

from mcp_server.schemas import CustomerCreateSchema
from mcp_server.tools.customers import (
    create_customer,
    delete_customer,
    get_customer,
    get_customers,
    update_customer,
)


def test_create_customer():
    schema = CustomerCreateSchema(name="Test Customer", email="test@example.com")
    result = create_customer(schema)
    assert "Successfully created customer 'Test Customer'" in result
    assert "ID" in result

def test_get_customers():
    # Setup
    schema = CustomerCreateSchema(name="Alice")
    create_customer(schema)
    schema = CustomerCreateSchema(name="Bob")
    create_customer(schema)
    
    result = get_customers()
    assert "Alice" in result
    assert "Bob" in result
    
    result = get_customers(name_filter="Alice")
    assert "Alice" in result
    assert "Bob" not in result

def test_get_customer():
    schema = CustomerCreateSchema(name="Single Customer")
    create_customer(schema)
    # The ID should be 1 since it's the first in a fresh db
    result = get_customer(1)
    assert "Single Customer" in result

def test_update_customer():
    schema = CustomerCreateSchema(name="Old Name")
    create_customer(schema)
    
    result = update_customer(1, name="New Name")
    assert "Successfully updated" in result
    
    details = get_customer(1)
    assert "New Name" in details

def test_delete_customer():
    schema = CustomerCreateSchema(name="To Delete")
    create_customer(schema)
    
    result = delete_customer(1)
    assert "Successfully deleted" in result
    
    result = get_customer(1)
    assert "not found" in result


# --- the trading fields (item 4 of the gap: the schemas dropped them) ---

def test_create_customer_carries_the_terms_ceiling_and_tax_number():
    create_customer(CustomerCreateSchema(
        name="Terms Customer",
        tax_id="GB123456789",
        payment_terms_days=30,
        credit_limit=5000.0,
        currency="GBP",
    ))

    details = get_customer(1)

    assert "- Tax ID: GB123456789" in details
    assert "- Payment Terms: 30 days" in details
    assert "- Credit Limit: 5000" in details
    assert "- Currency: GBP" in details


def test_update_customer_sets_the_credit_limit_and_terms():
    create_customer(CustomerCreateSchema(name="Limit Customer"))

    assert "- Credit Limit: not set" in get_customer(1)

    result = update_customer(1, credit_limit=2500.0, payment_terms_days=14)

    assert "Successfully updated" in result
    details = get_customer(1)
    assert "- Credit Limit: 2500" in details
    assert "- Payment Terms: 14 days" in details


def test_create_customer_refuses_a_currency_that_is_not_a_currency():
    with pytest.raises(PydanticValidationError):
        CustomerCreateSchema(name="Bad Currency", currency="POUNDS")
