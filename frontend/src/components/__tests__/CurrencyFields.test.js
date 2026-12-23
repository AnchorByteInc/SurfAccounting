import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import CurrencyFields from "../CurrencyFields.vue";

describe("CurrencyFields.vue", () => {
  const baseProps = {
    currency: "USD",
    baseCurrency: "USD",
    exchangeRate: null,
    rateSource: "manual",
    rateDate: "",
  };

  it("offers the currency picker", () => {
    const wrapper = mount(CurrencyFields, { props: baseProps });

    const select = wrapper.find("select");
    expect(select.classes()).toContain("form-select");
    expect(select.element.value).toBe("USD");
  });

  it("asks for no rate on a document in the ledger's currency, and says why", () => {
    const wrapper = mount(CurrencyFields, { props: baseProps });

    // No rate box, no rate source and no rate date: all three are meaningless
    // when the document converts at a factor of one.
    expect(wrapper.find('input[type="number"]').exists()).toBe(false);
    expect(wrapper.find('input[type="date"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("posts at a rate of 1");
    expect(wrapper.text()).toContain("There is no rate to enter");
  });

  it("asks for the rate, its source and its date on a foreign document", () => {
    const wrapper = mount(CurrencyFields, {
      props: { ...baseProps, currency: "EUR", exchangeRate: 1.07 },
    });

    expect(wrapper.find('input[type="number"]').element.value).toBe("1.07");
    expect(wrapper.text()).toContain("Exchange Rate (EUR → USD)");
    expect(wrapper.find("select").element.value).toBe("EUR");

    const sourceSelect = wrapper.findAll("select")[1];
    expect(sourceSelect.element.value).toBe("manual");
    expect(wrapper.find('input[type="date"]').exists()).toBe(true);
  });

  it("marks an estimated rate as provisional", () => {
    const wrapper = mount(CurrencyFields, {
      props: {
        ...baseProps,
        currency: "EUR",
        exchangeRate: 1.07,
        rateSource: "estimated",
      },
    });

    expect(wrapper.text()).toContain("This rate is provisional");
  });

  it("emits the typed rate as a number, and an empty box as null", async () => {
    const wrapper = mount(CurrencyFields, {
      props: { ...baseProps, currency: "EUR" },
    });
    const rate = wrapper.find('input[type="number"]');

    await rate.setValue("1.085");
    await rate.setValue("");

    expect(wrapper.emitted("update:exchangeRate")).toEqual([[1.085], [null]]);
  });

  it("emits the picked currency, source and date", async () => {
    const wrapper = mount(CurrencyFields, {
      props: { ...baseProps, currency: "EUR" },
    });

    await wrapper.findAll("select")[0].setValue("GBP");
    await wrapper.findAll("select")[1].setValue("statement");
    await wrapper.find('input[type="date"]').setValue("2026-02-01");

    expect(wrapper.emitted("update:currency")).toEqual([["GBP"]]);
    expect(wrapper.emitted("update:rateSource")).toEqual([["statement"]]);
    expect(wrapper.emitted("update:rateDate")).toEqual([["2026-02-01"]]);
  });
});
