from mcp_server.schemas import VendorCreateSchema
from mcp_server.tools.vendors import (
    create_vendor,
    delete_vendor,
    get_vendor,
    get_vendors,
    update_vendor,
)


def test_create_vendor():
    schema = VendorCreateSchema(name="Test Vendor", email="vendor@example.com")
    result = create_vendor(schema)
    assert "Successfully created vendor 'Test Vendor'" in result
    assert "ID" in result

def test_get_vendors():
    create_vendor(VendorCreateSchema(name="Vendor A"))
    create_vendor(VendorCreateSchema(name="Vendor B"))
    
    result = get_vendors()
    assert "Vendor A" in result
    assert "Vendor B" in result
    
    result = get_vendors(name_filter="Vendor A")
    assert "Vendor A" in result
    assert "Vendor B" not in result

def test_get_vendor():
    create_vendor(VendorCreateSchema(name="Single Vendor"))
    result = get_vendor(1)
    assert "Single Vendor" in result

def test_update_vendor():
    create_vendor(VendorCreateSchema(name="Old Vendor"))
    
    result = update_vendor(1, name="New Vendor")
    assert "Successfully updated" in result
    
    details = get_vendor(1)
    assert "New Vendor" in details

def test_delete_vendor():
    create_vendor(VendorCreateSchema(name="To Delete"))
    
    result = delete_vendor(1)
    assert "Successfully deleted" in result
    
    result = get_vendor(1)
    assert "not found" in result


# --- the trading fields, and the schema the create tool now loads ---

def test_create_vendor_carries_the_terms_ceiling_and_tax_number():
    create_vendor(VendorCreateSchema(
        name="Terms Vendor",
        tax_id="DE987654321",
        payment_terms_days=45,
        credit_limit=1000.0,
        currency="EUR",
    ))

    details = get_vendor(1)

    assert "- Tax ID: DE987654321" in details
    assert "- Payment Terms: 45 days" in details
    assert "- Credit Limit: 1000" in details
    assert "- Currency: EUR" in details


def test_update_vendor_sets_the_credit_limit_and_terms():
    create_vendor(VendorCreateSchema(name="Limit Vendor"))

    assert "- Credit Limit: not set" in get_vendor(1)

    result = update_vendor(1, credit_limit=750.0, payment_terms_days=7)

    assert "Successfully updated" in result
    details = get_vendor(1)
    assert "- Credit Limit: 750" in details
    assert "- Payment Terms: 7 days" in details


def test_create_vendor_refuses_an_address_that_is_not_an_email():
    create_vendor(VendorCreateSchema(name="Bad E-mail", email="not-an-email"))

    # The schema `POST /api/vendors` loads refuses it too, so no vendor is created
    # (Q-03) — the old hand-built `Vendor(...)` accepted anything.
    assert get_vendors() == "No vendors found."
