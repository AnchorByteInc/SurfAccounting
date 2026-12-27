import { createRouter, createWebHistory } from "vue-router";
import { useAuthStore } from "../stores/auth";
import BaseLayout from "../components/BaseLayout.vue";

const routes = [
  {
    path: "/",
    component: BaseLayout,
    meta: { requiresAuth: true, pageTitle: "Dashboard" },
    children: [
      {
        path: "",
        name: "Home",
        component: () => import("../views/HomeView.vue"),
        meta: { pageTitle: "Dashboard" },
      },
      {
        path: "customers",
        name: "CustomerList",
        component: () => import("../views/customers/CustomerListView.vue"),
        meta: { pageTitle: "Customers" },
      },
      {
        path: "customers/new",
        name: "CustomerCreate",
        component: () => import("../views/customers/CustomerFormView.vue"),
        meta: { pageTitle: "New Customer", backPath: "/customers" },
      },
      {
        path: "customers/:id/edit",
        name: "CustomerEdit",
        component: () => import("../views/customers/CustomerFormView.vue"),
        meta: { pageTitle: "Edit Customer", backPath: "/customers" },
      },
      {
        path: "vendors",
        name: "VendorList",
        component: () => import("../views/vendors/VendorListView.vue"),
        meta: { pageTitle: "Vendors" },
      },
      {
        path: "vendors/new",
        name: "VendorCreate",
        component: () => import("../views/vendors/VendorFormView.vue"),
        meta: { pageTitle: "New Vendor", backPath: "/vendors" },
      },
      {
        path: "vendors/:id/edit",
        name: "VendorEdit",
        component: () => import("../views/vendors/VendorFormView.vue"),
        meta: { pageTitle: "Edit Vendor", backPath: "/vendors" },
      },
      {
        path: "items",
        name: "ItemList",
        component: () => import("../views/items/ItemListView.vue"),
        meta: { pageTitle: "Products & Services" },
      },
      {
        path: "items/new",
        name: "ItemCreate",
        component: () => import("../views/items/ItemFormView.vue"),
        meta: { pageTitle: "New Item", backPath: "/items" },
      },
      {
        path: "items/:id/edit",
        name: "ItemEdit",
        component: () => import("../views/items/ItemFormView.vue"),
        meta: { pageTitle: "Edit Item", backPath: "/items" },
      },
      {
        path: "invoices",
        name: "InvoiceList",
        component: () => import("../views/invoices/InvoiceListView.vue"),
        meta: { pageTitle: "Invoices" },
      },
      {
        path: "invoices/new",
        name: "InvoiceCreate",
        component: () => import("../views/invoices/InvoiceFormView.vue"),
        meta: { pageTitle: "New Invoice", backPath: "/invoices" },
      },
      {
        path: "invoices/:id/edit",
        name: "InvoiceEdit",
        component: () => import("../views/invoices/InvoiceFormView.vue"),
        meta: { pageTitle: "Edit Invoice", backPath: "/invoices" },
      },
      {
        path: "bills",
        name: "BillList",
        component: () => import("../views/bills/BillListView.vue"),
        meta: { pageTitle: "Bills" },
      },
      {
        path: "bills/new",
        name: "BillCreate",
        component: () => import("../views/bills/BillFormView.vue"),
        meta: { pageTitle: "New Bill", backPath: "/bills" },
      },
      {
        path: "bills/:id/edit",
        name: "BillEdit",
        component: () => import("../views/bills/BillFormView.vue"),
        meta: { pageTitle: "Edit Bill", backPath: "/bills" },
      },
      {
        path: "credit-notes",
        name: "CreditNoteList",
        component: () => import("../views/credit_notes/CreditNoteListView.vue"),
        meta: { pageTitle: "Credit Notes" },
      },
      {
        path: "credit-notes/new",
        name: "CreditNoteCreate",
        component: () => import("../views/credit_notes/CreditNoteFormView.vue"),
        meta: { pageTitle: "New Credit Note", backPath: "/credit-notes" },
      },
      {
        path: "credit-notes/:id/edit",
        name: "CreditNoteEdit",
        component: () => import("../views/credit_notes/CreditNoteFormView.vue"),
        meta: { pageTitle: "Edit Credit Note", backPath: "/credit-notes" },
      },
      {
        path: "payments",
        name: "PaymentList",
        component: () => import("../views/payments/PaymentListView.vue"),
        meta: { pageTitle: "Payments" },
      },
      {
        path: "bank-accounts",
        name: "BankAccountList",
        component: () =>
          import("../views/bank_accounts/BankAccountListView.vue"),
        meta: { pageTitle: "Bank & Card Accounts" },
      },
      {
        path: "bank-accounts/new",
        name: "BankAccountCreate",
        component: () =>
          import("../views/bank_accounts/BankAccountFormView.vue"),
        meta: {
          pageTitle: "New Bank or Card Account",
          backPath: "/bank-accounts",
        },
      },
      {
        path: "bank-accounts/:id/edit",
        name: "BankAccountEdit",
        component: () =>
          import("../views/bank_accounts/BankAccountFormView.vue"),
        meta: {
          pageTitle: "Edit Bank or Card Account",
          backPath: "/bank-accounts",
        },
      },
      {
        // One screen per account: it opens (or resumes) the reconciliation that
        // is in progress and lists the ones already completed.
        path: "bank-accounts/:id/reconcile",
        name: "BankReconciliation",
        component: () =>
          import("../views/bank_accounts/ReconciliationView.vue"),
        meta: { pageTitle: "Reconcile Account", backPath: "/bank-accounts" },
      },
      {
        path: "quotes",
        name: "QuoteList",
        component: () => import("../views/quotes/QuoteListView.vue"),
        meta: { pageTitle: "Quotes" },
      },
      {
        path: "quotes/new",
        name: "QuoteCreate",
        component: () => import("../views/quotes/QuoteFormView.vue"),
        meta: { pageTitle: "New Quote", backPath: "/quotes" },
      },
      {
        path: "quotes/:id/edit",
        name: "QuoteEdit",
        component: () => import("../views/quotes/QuoteFormView.vue"),
        meta: { pageTitle: "Edit Quote", backPath: "/quotes" },
      },
      {
        path: "purchase-orders",
        name: "PurchaseOrderList",
        component: () =>
          import("../views/purchase_orders/PurchaseOrderListView.vue"),
        meta: { pageTitle: "Purchase Orders" },
      },
      {
        path: "purchase-orders/new",
        name: "PurchaseOrderCreate",
        component: () =>
          import("../views/purchase_orders/PurchaseOrderFormView.vue"),
        meta: { pageTitle: "New Purchase Order", backPath: "/purchase-orders" },
      },
      {
        path: "purchase-orders/:id/edit",
        name: "PurchaseOrderEdit",
        component: () =>
          import("../views/purchase_orders/PurchaseOrderFormView.vue"),
        meta: {
          pageTitle: "Edit Purchase Order",
          backPath: "/purchase-orders",
        },
      },
      {
        path: "recurring",
        name: "RecurringList",
        component: () => import("../views/recurring/RecurringListView.vue"),
        meta: { pageTitle: "Recurring Documents" },
      },
      {
        path: "recurring/new",
        name: "RecurringCreate",
        component: () => import("../views/recurring/RecurringFormView.vue"),
        meta: { pageTitle: "New Recurring Document", backPath: "/recurring" },
      },
      {
        path: "recurring/:id/edit",
        name: "RecurringEdit",
        component: () => import("../views/recurring/RecurringFormView.vue"),
        meta: { pageTitle: "Edit Recurring Document", backPath: "/recurring" },
      },
      {
        path: "dunning",
        name: "Dunning",
        component: () => import("../views/dunning/DunningView.vue"),
        meta: { pageTitle: "Dunning" },
      },
      {
        path: "journals",
        name: "JournalList",
        component: () => import("../views/journals/JournalListView.vue"),
        meta: { pageTitle: "General Journal Entries" },
      },
      {
        path: "journals/new",
        name: "JournalCreate",
        component: () => import("../views/journals/JournalFormView.vue"),
        meta: { pageTitle: "New Journal Entry", backPath: "/journals" },
      },
      {
        path: "journals/:id/edit",
        name: "JournalEdit",
        component: () => import("../views/journals/JournalFormView.vue"),
        meta: { pageTitle: "Edit Journal Entry", backPath: "/journals" },
      },
      {
        path: "reports",
        name: "ReportsDashboard",
        component: () => import("../views/reports/ReportsDashboardView.vue"),
        meta: { pageTitle: "Financial Reports" },
      },
      {
        path: "reports/income-statement",
        name: "IncomeStatement",
        component: () => import("../views/reports/IncomeStatementView.vue"),
        meta: { pageTitle: "Income Statement", backPath: "/reports" },
      },
      {
        path: "reports/balance-sheet",
        name: "BalanceSheet",
        component: () => import("../views/reports/BalanceSheetView.vue"),
        meta: { pageTitle: "Balance Sheet", backPath: "/reports" },
      },
      {
        path: "reports/cash-flow",
        name: "CashFlow",
        component: () => import("../views/reports/CashFlowView.vue"),
        meta: { pageTitle: "Statement of Cash Flows", backPath: "/reports" },
      },
      {
        path: "reports/ar-aging",
        name: "ARAging",
        component: () => import("../views/reports/ARAgingView.vue"),
        meta: { pageTitle: "A/R Aging", backPath: "/reports" },
      },
      {
        path: "reports/ap-aging",
        name: "APAging",
        component: () => import("../views/reports/APAgingView.vue"),
        meta: { pageTitle: "A/P Aging", backPath: "/reports" },
      },
      {
        path: "reports/trial-balance",
        name: "TrialBalance",
        component: () => import("../views/reports/TrialBalanceView.vue"),
        meta: { pageTitle: "Trial Balance", backPath: "/reports" },
      },
      {
        path: "reports/general-ledger",
        name: "GeneralLedger",
        component: () => import("../views/reports/GeneralLedgerView.vue"),
        meta: { pageTitle: "General Ledger", backPath: "/reports" },
      },
      {
        path: "reports/tax-return",
        name: "TaxReturn",
        component: () => import("../views/reports/TaxReturnView.vue"),
        meta: { pageTitle: "Tax Return", backPath: "/reports" },
      },
      {
        path: "reports/customer-statement",
        name: "CustomerStatement",
        component: () => import("../views/reports/StatementView.vue"),
        props: { kind: "customer" },
        meta: { pageTitle: "Customer Statement", backPath: "/reports" },
      },
      {
        path: "reports/vendor-statement",
        name: "VendorStatement",
        component: () => import("../views/reports/StatementView.vue"),
        props: { kind: "vendor" },
        meta: { pageTitle: "Vendor Statement", backPath: "/reports" },
      },
      {
        path: "reports/integrity-check",
        name: "IntegrityCheck",
        component: () => import("../views/reports/IntegrityCheckView.vue"),
        meta: { pageTitle: "Integrity Check", backPath: "/reports" },
      },
      {
        path: "settings",
        meta: { pageTitle: "Settings" },
        children: [
          {
            path: "",
            name: "Settings",
            component: () => import("../views/settings/SettingsView.vue"),
            meta: { pageTitle: "Settings" },
          },
          {
            path: "branding",
            name: "BrandingSettings",
            component: () =>
              import("../views/settings/BrandingSettingsView.vue"),
            meta: {
              pageTitle: "Branding & Business",
              backPath: "/settings",
              requiresAdmin: true,
            },
          },
          {
            path: "account",
            name: "AccountSettings",
            component: () =>
              import("../views/settings/AccountSettingsView.vue"),
            meta: { pageTitle: "Account settings", backPath: "/settings" },
          },
          {
            // The password form lives on the account page now; this keeps an old
            // link or a bookmark working instead of landing on a blank route.
            path: "password",
            redirect: { name: "AccountSettings" },
          },
          {
            path: "accounts",
            name: "AccountList",
            component: () => import("../views/accounts/AccountListView.vue"),
            meta: { pageTitle: "Chart of Accounts", backPath: "/settings" },
          },
          {
            path: "accounts/new",
            name: "AccountCreate",
            component: () => import("../views/accounts/AccountFormView.vue"),
            meta: { pageTitle: "New Account", backPath: "/settings/accounts" },
          },
          {
            path: "accounts/:id/edit",
            name: "AccountEdit",
            component: () => import("../views/accounts/AccountFormView.vue"),
            meta: { pageTitle: "Edit Account", backPath: "/settings/accounts" },
          },
          {
            path: "accounting-periods",
            name: "AccountingPeriodList",
            component: () =>
              import("../views/accounting_periods/AccountingPeriodListView.vue"),
            meta: {
              pageTitle: "Accounting Periods",
              backPath: "/settings",
              requiresAdmin: true,
            },
          },
          {
            path: "opening-balances",
            name: "OpeningBalances",
            component: () =>
              import("../views/settings/OpeningBalancesView.vue"),
            meta: { pageTitle: "Opening Balances", backPath: "/settings" },
          },
          {
            path: "audit-log",
            name: "AuditLog",
            component: () => import("../views/settings/AuditLogView.vue"),
            meta: {
              pageTitle: "Audit Trail",
              backPath: "/settings",
              requiresAdmin: true,
            },
          },
          {
            path: "taxes",
            name: "TaxList",
            component: () => import("../views/settings/TaxListView.vue"),
            meta: { pageTitle: "Tax Management", backPath: "/settings" },
          },
          {
            path: "taxes/new",
            name: "TaxCreate",
            component: () => import("../views/settings/TaxFormView.vue"),
            meta: { pageTitle: "New Tax", backPath: "/settings/taxes" },
          },
          {
            path: "taxes/:id/edit",
            name: "TaxEdit",
            component: () => import("../views/settings/TaxFormView.vue"),
            meta: { pageTitle: "Edit Tax", backPath: "/settings/taxes" },
          },
          {
            path: "users",
            name: "UserList",
            component: () => import("../views/settings/UserListView.vue"),
            meta: {
              pageTitle: "User Management",
              backPath: "/settings",
              requiresAdmin: true,
            },
          },
          {
            path: "users/new",
            name: "UserCreate",
            component: () => import("../views/settings/UserFormView.vue"),
            meta: {
              pageTitle: "New User",
              backPath: "/settings/users",
              requiresAdmin: true,
            },
          },
          {
            path: "api-keys",
            name: "ApiKeyList",
            component: () => import("../views/settings/ApiKeyListView.vue"),
            meta: {
              pageTitle: "API Keys",
              backPath: "/settings",
              requiresAdmin: true,
            },
          },
          {
            path: "api-keys/new",
            name: "ApiKeyCreate",
            component: () => import("../views/settings/ApiKeyFormView.vue"),
            meta: {
              pageTitle: "New API Key",
              backPath: "/settings/api-keys",
              requiresAdmin: true,
            },
          },
          {
            path: "data-transfer",
            name: "DataTransfer",
            component: () => import("../views/settings/DataTransferView.vue"),
            meta: {
              pageTitle: "Data Transfer",
              backPath: "/settings",
              requiresAdmin: true,
            },
          },
        ],
      },
    ],
  },
  // One printable screen serves every document the application sends out; the
  // route says which kind it is and `utils/printableDocuments.js` says what that
  // kind differs in.
  {
    path: "/invoices/:id/print",
    name: "InvoicePrint",
    component: () => import("../views/documents/DocumentPrintView.vue"),
    props: { kind: "invoice" },
    meta: { requiresAuth: true },
  },
  {
    path: "/quotes/:id/print",
    name: "QuotePrint",
    component: () => import("../views/documents/DocumentPrintView.vue"),
    props: { kind: "quote" },
    meta: { requiresAuth: true },
  },
  {
    path: "/purchase-orders/:id/print",
    name: "PurchaseOrderPrint",
    component: () => import("../views/documents/DocumentPrintView.vue"),
    props: { kind: "purchase_order" },
    meta: { requiresAuth: true },
  },
  {
    path: "/bills/:id/print",
    name: "BillPrint",
    component: () => import("../views/documents/DocumentPrintView.vue"),
    props: { kind: "bill" },
    meta: { requiresAuth: true },
  },
  {
    path: "/credit-notes/:id/print",
    name: "CreditNotePrint",
    component: () => import("../views/documents/DocumentPrintView.vue"),
    props: { kind: "credit_note" },
    meta: { requiresAuth: true },
  },
  {
    path: "/login",
    name: "Login",
    component: () => import("../views/LoginView.vue"),
    meta: { requiresGuest: true },
  },
  {
    path: "/setup",
    name: "Setup",
    component: () => import("../views/SetupView.vue"),
    meta: { requiresGuest: true, pageTitle: "Set Up" },
  },
];

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
});

/**
 * The navigation guard.
 *
 * Async, because two of the answers it needs are not in the store: whether this
 * installation has been claimed yet, and who the access token belongs to.
 * Returning a location redirects there; returning `true` lets the navigation
 * through.
 *
 * `to.meta` is merged down the matched route records, so a child of the `/`
 * layout inherits `requiresAuth` from it.
 */
export async function authGuard(to) {
  const authStore = useAuthStore();

  if (to.meta.requiresGuest) {
    // An empty installation cannot be signed into — there is no account yet —
    // so the setup screen is the only way in, and the only way out is to claim
    // the installation.
    if (await authStore.checkSetup()) {
      return to.name === "Setup" ? true : { path: "/setup" };
    }

    // Setup is done: the screen has nothing left to do, and a signed-in person
    // has no business on the sign-in form.
    if (to.name === "Setup") return { path: "/login" };
    return authStore.isAuthenticated ? { path: "/" } : true;
  }

  if (to.meta.requiresAuth) {
    if (!authStore.isAuthenticated) return { path: "/login" };

    // The role is not in the token: it is re-read from the API, which also
    // notices a session that ended while the tab was closed.
    if (!authStore.user) {
      try {
        await authStore.fetchUser();
      } catch {
        // The client has already ended a session it could not refresh; the
        // sign-in screen is where that belongs.
        return { path: "/login" };
      }
    }

    // A member does the bookkeeping; only an administrator decides who else may
    // use the installation, and what it is configured as.
    if (to.meta.requiresAdmin && !authStore.isAdmin) return { path: "/" };
  }

  return true;
}

router.beforeEach(authGuard);

export default router;
