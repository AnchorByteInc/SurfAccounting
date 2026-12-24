import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import CreditLimitNotice from "../CreditLimitNotice.vue";

const check = (overrides = {}) => ({
  name: "Limited Co",
  limit: 1000,
  outstanding: 200,
  projected: 1500,
  exceeded: true,
  ...overrides,
});

const mountWith = (props) =>
  mount(CreditLimitNotice, { props: { currency: "USD", ...props } });

describe("CreditLimitNotice.vue", () => {
  it("names the counterparty, the projection and the limit", () => {
    const wrapper = mountWith({ check: check(), kind: "invoice" });

    expect(wrapper.text()).toContain("Limited Co");
    expect(wrapper.text()).toContain("$1,500.00");
    expect(wrapper.text()).toContain("$1,000.00");
    expect(wrapper.text()).toContain("$200.00");
  });

  it("says who can exceed it, in the verb the document uses", () => {
    expect(mountWith({ check: check(), kind: "invoice" }).text()).toContain(
      "post it anyway",
    );
    expect(mountWith({ check: check(), kind: "bill" }).text()).toContain(
      "approve it anyway",
    );
  });

  it("renders nothing when the document is within the limit", () => {
    const wrapper = mountWith({ check: check({ exceeded: false }) });

    expect(wrapper.text()).toBe("");
  });

  it("renders nothing when the counterparty has no limit", () => {
    expect(mountWith({ check: null }).text()).toBe("");
  });

  it("formats in the ledger's currency, not the document's", () => {
    const wrapper = mountWith({ check: check(), currency: "EUR" });

    expect(wrapper.text()).toContain("€1,500.00");
  });
});
