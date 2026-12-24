// ESLint configuration for the customer SPA.
//
// Prettier owns formatting (`npx prettier --check .` in CI) and this config owns
// correctness, so no stylistic rule is enabled here: the two must never disagree
// about the same line. What is enabled is ESLint's recommended JavaScript rules,
// the flat "essential" set of Vue rules, and the three project rules below —
// they exist because nothing else catches the two bug classes M-23 names, and
// each of them shipped once already (Q-08, Q-09).
//
// One limit worth knowing before adding a rule here: a core rule is matched
// against a component's `<script>` block, not its `<template>`. vue-eslint-parser
// only exposes template expressions to rules that opt in through
// `defineTemplateBodyVisitor`, which a declarative `no-restricted-syntax` selector
// cannot do. The formatters and codes Q-09 removed were written in `<script>`, and
// that is the half these rules police; a `{{ }}` expression is not covered.
import js from "@eslint/js";
import pluginVue from "eslint-plugin-vue";
import globals from "globals";

import { CURRENCIES } from "./src/utils/currencies.js";

//: Where display formatting and money arithmetic are allowed to live. Every
//: other file formats through `formatMoney` and rounds through `roundMoney`.
const CURRENCIES_MODULE = "src/utils/currencies.js";
const MONEY_MODULE = "src/utils/money.js";

//: A field whose name says it holds money. One alternation, used by every money
//: rule below, anchored so the money word has to be the *last* segment of the
//: name: `total_rows` and `days_overdue` are a count and a date, while
//: `currency_total` and `line.unit_price` are amounts. The rules match it
//: case-insensitively and `_?` covers both spellings, because the API's fields are
//: snake case (`unit_price`) and the SPA's own are camel case (`unitPrice`).
const MONEY_FIELD =
  "(?:amounts?|totals?|subtotals?|balances?|prices?|debits?|credits?|paid|due|rates?|unit_?price|unit_?cost|line_?total|line_?amount|exchange_?rate|settlement_?amount|tax_?amount|tax(?:es)?|credit_?limit)";
const MONEY_NAME = `(?:[a-zA-Z0-9]+_)*${MONEY_FIELD}`;

//: `Intl.NumberFormat`, and a `toLocaleString` asked for a currency, are how a
//: screen prints a symbol of its own choosing — which is what put `$` on a euro
//: ledger's invoices (Q-09). `currencies.js` is the one place that may build a
//: formatter; everywhere else a screen calls `formatMoney(amount, currency)` with
//: the ledger's currency from `useLedgerCurrency()`.
const CURRENCY_FORMATTER_RULES = [
  {
    selector:
      "MemberExpression[object.name='Intl'][property.name='NumberFormat']",
    message:
      "Format money with formatMoney(amount, currency) from src/utils/currencies.js: a formatter built here prints a currency of its own choosing rather than the ledger's (Q-09). A formatter for something that is not money — a row count — disables this line and says why.",
  },
  {
    selector:
      "CallExpression[callee.property.name='toLocaleString'] ObjectExpression > Property[key.name=/^(currency|style)$/]",
    message:
      "Format money with formatMoney(amount, currency) from src/utils/currencies.js: toLocaleString asked for a currency prints that one, not the ledger's (Q-09).",
  },
];

//: A currency code is a property of the installation, not of a screen: the
//: settings row holds it and `useLedgerCurrency()` reads it. A literal here is
//: the other half of Q-09 — sixteen formatters each spelling out "USD".
const CURRENCY_CODE_RULES = [
  {
    selector: `Literal[value=/^(${CURRENCIES.map((currency) => currency.code).join("|")})$/]`,
    message:
      "A currency code belongs in src/utils/currencies.js: import DEFAULT_CURRENCY, or read the ledger's own code with useLedgerCurrency(), instead of hard-coding one (Q-09).",
  },
  {
    // Any three letters, so a code outside the picker's list is caught too: an
    // installation whose ledger is in AED gets no dollar sign either. A blank
    // value means "the ledger's own currency" and is not a code.
    selector:
      "Property[key.name=/^(default_|base_)?currency$/] > Literal[value=/^[A-Za-z]{3}$/]",
    message:
      "A currency code belongs in src/utils/currencies.js: import DEFAULT_CURRENCY, or read the ledger's own code with useLedgerCurrency(), instead of hard-coding one (Q-09).",
  },
];

//: The API sends every amount as a decimal string carrying the currency's full
//: precision, and a binary float carries 15-17 significant digits, so a
//: `parseFloat`/`Number` on an amount is how a figure reaches the ledger as a
//: different number (Q-08). A screen may look at an amount without computing it —
//: compare it with zero, or test it for truthiness — and it may round one in the
//: currency with `roundMoney`/`sumMoney`; those are the `:not(...)` clauses, and
//: everything else is a conversion. Quantities, percentages, page numbers and
//: file sizes are not money and are not matched at all, because the operand has to
//: be named as one.
const MONEY_RULES = [
  {
    selector: "CallExpression[callee.name='parseFloat']",
    message:
      "Money is not parsed with parseFloat: use moneyString() from src/utils/money.js to carry an amount's digits through untouched (Q-08).",
  },
  {
    selector: `CallExpression[callee.property.name='toFixed'][callee.object.name=/${MONEY_NAME}/i]`,
    message:
      "Money is formatted with formatMoney(amount, currency) from src/utils/currencies.js, not toFixed(2): the ledger's currency may have no minor unit, or three (Q-08).",
  },
  {
    selector: `CallExpression[callee.property.name='toFixed'][callee.object.property.name=/${MONEY_NAME}/i]`,
    message:
      "Money is formatted with formatMoney(amount, currency) from src/utils/currencies.js, not toFixed(2): the ledger's currency may have no minor unit, or three (Q-08).",
  },
  ...["name", "property.name", "object.name"].map((operand) => ({
    selector: `CallExpression[callee.name='Number'][arguments.0.${operand}=/${MONEY_NAME}/i]:not(CallExpression[callee.name=/^(roundMoney|sumMoney|minorUnits)$/] *):not(BinaryExpression[operator=/^(===|!==|==|!=|>|>=|<|<=)$/] *):not(ConditionalExpression > *)`,
    message:
      "Convert an amount with Number() only to compare it with zero, or to round it with roundMoney()/sumMoney() from src/utils/money.js; anywhere else the conversion drops the precision the API sent (Q-08).",
  })),
];

//: The rules that apply to the application's own code.
const PROJECT_RULES = [
  "error",
  ...CURRENCY_FORMATTER_RULES,
  ...CURRENCY_CODE_RULES,
  ...MONEY_RULES,
];

export default [
  {
    // Flat config has no `.eslintignore`: build output, installed packages and
    // coverage reports are excluded here instead.
    ignores: ["dist/**", "node_modules/**", "coverage/**"],
  },

  js.configs.recommended,
  ...pluginVue.configs["flat/essential"],

  {
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: { ...globals.browser },
    },
    rules: {
      "no-restricted-syntax": PROJECT_RULES,
      // A rest element is how a fixture drops the field it is not testing
      // (`const { lines, ...row } = makeReconciliation()`): the omitted binding
      // is the point of the line, not dead code.
      "no-unused-vars": ["error", { ignoreRestSiblings: true }],
    },
  },

  {
    // A test states its expectations with amounts and currency codes of its own,
    // because that is what a fixture is, so the money and currency-code rules are
    // for the application's own code. A test still may not build a formatter of
    // its own: it asserts against `formatMoney`'s output instead. `vitest.config`
    // runs the suite with `globals: true`, so those names are defined here too.
    files: ["**/__tests__/**", "**/*.test.js"],
    languageOptions: { globals: { ...globals.vitest } },
    rules: {
      "no-restricted-syntax": ["error", ...CURRENCY_FORMATTER_RULES],
    },
  },

  {
    // The two modules the rules above point at: `currencies.js` builds the one
    // formatter and spells out the codes, `money.js` converts and rounds. They
    // are the exception, so they are exempt from the whole set.
    files: [CURRENCIES_MODULE, MONEY_MODULE],
    rules: {
      "no-restricted-syntax": "off",
    },
  },

  {
    // The config itself is Node code rather than browser code.
    files: ["*.config.js"],
    languageOptions: { globals: { ...globals.node } },
  },
];
