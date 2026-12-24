import { describe, it, expect } from "vitest";
import {
  DEFAULT_MINOR_UNITS,
  minorUnits,
  moneyString,
  percentToRate,
  rateToPercent,
  roundMoney,
  sumMoney,
} from "../money";

describe("minorUnits", () => {
  it("gives a normal currency two decimals", () => {
    expect(minorUnits("USD")).toBe(2);
    expect(minorUnits("EUR")).toBe(2);
    expect(minorUnits("GBP")).toBe(2);
  });

  it("knows the zero-decimal currencies", () => {
    expect(minorUnits("JPY")).toBe(0);
    expect(minorUnits("KRW")).toBe(0);
    expect(minorUnits("ISK")).toBe(0);
    expect(minorUnits("VND")).toBe(0);
  });

  it("knows the three-decimal currencies", () => {
    expect(minorUnits("BHD")).toBe(3);
    expect(minorUnits("KWD")).toBe(3);
    expect(minorUnits("TND")).toBe(3);
  });

  it("defaults to two decimals for an unknown or missing currency", () => {
    expect(minorUnits("XYZ")).toBe(DEFAULT_MINOR_UNITS);
    expect(minorUnits("XYZ")).toBe(2);
    expect(minorUnits(undefined)).toBe(2);
    expect(minorUnits("")).toBe(2);
  });

  it("does not care about case or surrounding spaces", () => {
    expect(minorUnits("jpy")).toBe(0);
    expect(minorUnits(" bhd ")).toBe(3);
  });
});

describe("roundMoney", () => {
  it("rounds to the currency's two decimals", () => {
    expect(roundMoney("12.345", "USD")).toBe(12.35);
    expect(roundMoney(12.344, "USD")).toBe(12.34);
    expect(roundMoney("0.00", "USD")).toBe(0);
    expect(roundMoney(1235, "USD")).toBe(1235);
  });

  it("rounds a zero-decimal currency to whole units", () => {
    expect(roundMoney("1234.56", "JPY")).toBe(1235);
    expect(roundMoney("1234.4", "JPY")).toBe(1234);
    expect(roundMoney("0.00", "KRW")).toBe(0);
  });

  it("rounds a three-decimal currency to three decimals", () => {
    expect(roundMoney("1.2345", "BHD")).toBe(1.235);
    expect(roundMoney("1.2344", "BHD")).toBe(1.234);
    expect(roundMoney("10.5", "KWD")).toBe(10.5);
  });

  it("rounds halves up, exactly as the ledger does", () => {
    expect(roundMoney(0.005, "USD")).toBe(0.01);
    expect(roundMoney("0.015", "USD")).toBe(0.02);
    // 1.005 * 100 is 100.49999999999999 in floating point; the ledger says 1.01.
    expect(roundMoney(1.005, "USD")).toBe(1.01);
    expect(roundMoney(1.2345, "BHD")).toBe(1.235);
  });

  it("rounds halves away from zero on the negative side too", () => {
    expect(roundMoney(-0.005, "USD")).toBe(-0.01);
    expect(roundMoney(-1.2345, "BHD")).toBe(-1.235);
    expect(roundMoney(-12.344, "USD")).toBe(-12.34);
  });

  it("falls back to two decimals for an unknown currency", () => {
    expect(roundMoney("1.2345", "XYZ")).toBe(1.23);
    expect(roundMoney("1.2355", "XYZ")).toBe(1.24);
    expect(roundMoney("1.2345")).toBe(1.23);
  });

  it("treats a missing or unparseable amount as zero", () => {
    expect(roundMoney(null, "USD")).toBe(0);
    expect(roundMoney(undefined, "USD")).toBe(0);
    expect(roundMoney("", "USD")).toBe(0);
    expect(roundMoney("not a number", "USD")).toBe(0);
  });
});

describe("rateToPercent", () => {
  it("shows a stored rate as a percentage", () => {
    expect(rateToPercent("0.07")).toBe("7");
    expect(rateToPercent("0.1")).toBe("10");
    expect(rateToPercent("0")).toBe("0");
  });

  it("keeps all six decimals the ledger stores", () => {
    // The whole point of the change: 8.875 % is 0.08875, not 0.09 or 8.87.
    expect(rateToPercent("0.08875")).toBe("8.875");
    expect(rateToPercent("0.000001")).toBe("0.0001");
    expect(rateToPercent("0.123456")).toBe("12.3456");
  });

  it("drops the trailing zeros of a padded rate", () => {
    expect(rateToPercent("0.070000")).toBe("7");
    expect(rateToPercent("0.088750")).toBe("8.875");
  });

  it("handles a rate the API sent as a number", () => {
    expect(rateToPercent(0.08875)).toBe("8.875");
    expect(rateToPercent(0.2)).toBe("20");
  });

  it("leaves the field blank rather than showing NaN", () => {
    expect(rateToPercent(null)).toBe("");
    expect(rateToPercent(undefined)).toBe("");
    expect(rateToPercent("")).toBe("");
    expect(rateToPercent("not a number")).toBe("");
  });
});

describe("percentToRate", () => {
  it("turns the typed percentage into the rate the API stores", () => {
    expect(percentToRate("7")).toBe("0.07");
    expect(percentToRate("10")).toBe("0.1");
    expect(percentToRate("8.875")).toBe("0.08875");
    expect(percentToRate("0")).toBe("0");
  });

  it("shifts the decimal point in the text, never through a float", () => {
    // `parseFloat("8.875") / 100` is 0.08875 in the printout but not in the
    // ledger's six decimals; the string shift is exact.
    expect(percentToRate("0.0001")).toBe("0.000001");
    expect(percentToRate("12.3456")).toBe("0.123456");
    expect(percentToRate("125")).toBe("1.25");
  });

  it("round-trips every rate the ledger can hold", () => {
    for (const percent of ["8.875", "7", "0", "12.3456", "0.0001"]) {
      expect(rateToPercent(percentToRate(percent))).toBe(percent);
    }
  });

  it("refuses text that is not a number", () => {
    expect(percentToRate("")).toBeNull();
    expect(percentToRate("abc")).toBeNull();
    expect(percentToRate("1.2.3")).toBeNull();
    expect(percentToRate(null)).toBeNull();
    expect(percentToRate(undefined)).toBeNull();
  });
});

describe("sumMoney", () => {
  it("adds the amounts the API sent and rounds the total once", () => {
    // The journal list's entry total: the lines are decimal strings, and adding
    // them as floats gives 0.30000000000000004 (Q-08).
    expect(sumMoney(["0.10", "0.20"], "EUR")).toBe(0.3);
    expect(sumMoney(["100.00", "23.45", "0.55"], "EUR")).toBe(124);
  });

  it("rounds half away from zero, the way the ledger does", () => {
    // 1.005 is 1.00499999999999989 as a float; the ledger's ROUND_HALF_UP says
    // 1.01, and a total shown beside the lines has to say the same.
    expect(sumMoney(["1.005"], "EUR")).toBe(1.01);
    expect(sumMoney(["-1.005"], "EUR")).toBe(-1.01);
  });

  it("rounds in the currency's own minor unit", () => {
    // A yen ledger has no cents to keep: 200.4 yen is 200.
    expect(sumMoney(["100.4", "100.0"], "JPY")).toBe(200);
    // A dinar ledger keeps three decimals.
    expect(sumMoney(["1.0004", "1.0004"], "BHD")).toBe(2.001);
  });

  it("totals nothing as zero", () => {
    expect(sumMoney([], "EUR")).toBe(0);
    expect(sumMoney(undefined, "EUR")).toBe(0);
    expect(sumMoney([null, "", "0.00"], "EUR")).toBe(0);
  });
});

describe("moneyString", () => {
  it("sends the amount as the decimal string the API stores", () => {
    expect(moneyString(100)).toBe("100");
    expect(moneyString("100.00")).toBe("100.00");
    expect(moneyString(" 123.45 ")).toBe("123.45");
    expect(moneyString(0)).toBe("0");
  });

  it("sends a blank field as null, which is what the API means by 'not set'", () => {
    expect(moneyString("")).toBeNull();
    expect(moneyString("   ")).toBeNull();
    expect(moneyString(null)).toBeNull();
    expect(moneyString(undefined)).toBeNull();
  });

  it("refuses text that is not a number", () => {
    expect(moneyString("abc")).toBeNull();
    expect(moneyString("1.2.3")).toBeNull();
    expect(moneyString("1,234.00")).toBeNull();
  });
});
