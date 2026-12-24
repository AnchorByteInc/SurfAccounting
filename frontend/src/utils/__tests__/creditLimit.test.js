import { describe, it, expect } from "vitest";
import { creditLimitCheck, creditLimitRefusal } from "../creditLimit";

// The counterparty as the API sends it: `balance` and `credit_limit` are decimal
// strings on the customer/vendor record.
const customer = (overrides = {}) => ({
  name: "Limited Co",
  balance: "200.00",
  credit_limit: "1000.00",
  ...overrides,
});

describe("creditLimitCheck", () => {
  it("adds the document to what is already owed", () => {
    const check = creditLimitCheck(customer(), 300, "USD");

    expect(check).toMatchObject({
      name: "Limited Co",
      limit: 1000,
      outstanding: 200,
      projected: 500,
      exceeded: false,
    });
  });

  it("says the limit is exceeded once the document tips it over", () => {
    const check = creditLimitCheck(customer(), 900, "USD");

    expect(check.projected).toBe(1100);
    expect(check.exceeded).toBe(true);
  });

  it("does not call exactly reaching the limit an excess", () => {
    // "The most they may owe" includes the limit itself.
    expect(creditLimitCheck(customer(), 800, "USD").exceeded).toBe(false);
  });

  it("has nothing to say when the counterparty has no limit", () => {
    expect(
      creditLimitCheck(customer({ credit_limit: null }), 5000, "USD"),
    ).toBeNull();
    expect(creditLimitCheck(null, 5000, "USD")).toBeNull();
  });

  it("rounds the projection in the currency it is stated in", () => {
    // A yen limit has no minor unit, so the projection is a whole yen.
    const check = creditLimitCheck(
      customer({ balance: "0", credit_limit: "1000" }),
      100.4,
      "JPY",
    );
    expect(check.projected).toBe(100);
  });
});

describe("creditLimitRefusal", () => {
  it("reads the figures out of the API's refusal", () => {
    const refusal = creditLimitRefusal({
      response: {
        data: {
          message: "Posting INV-0001 would take Limited Co to 1,500.00…",
          error: "credit_limit_exceeded",
          credit_limit: {
            limit: "1000.00",
            outstanding: "0.00",
            projected: "1500.00",
          },
        },
      },
    });

    expect(refusal).toEqual({
      message: "Posting INV-0001 would take Limited Co to 1,500.00…",
      limit: 1000,
      outstanding: 0,
      projected: 1500,
    });
  });

  it("is null for any other failure", () => {
    expect(
      creditLimitRefusal({ response: { data: { message: "Nope" } } }),
    ).toBeNull();
    expect(
      creditLimitRefusal({ response: { data: { error: "validation_error" } } }),
    ).toBeNull();
    expect(creditLimitRefusal(new Error("Network Error"))).toBeNull();
    expect(creditLimitRefusal(undefined)).toBeNull();
  });
});
