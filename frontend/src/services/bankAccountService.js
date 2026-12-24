import api from "./api";

// A bank account is configuration: it points at one asset ledger account and is
// what a reconciliation compares the bank's statement against. Every amount the
// API sends for one is already a string in the ledger's currency.
export default {
  getBankAccounts(params) {
    return api.get("/bank_accounts", { params });
  },
  getBankAccount(id) {
    return api.get(`/bank_accounts/${id}`);
  },
  createBankAccount(data) {
    return api.post("/bank_accounts", data);
  },
  updateBankAccount(id, data) {
    return api.put(`/bank_accounts/${id}`, data);
  },
  // Refused while the account has a reconciliation: a completed one is the
  // record of a period agreed with the bank, and its drafts have to go first.
  deleteBankAccount(id) {
    return api.delete(`/bank_accounts/${id}`);
  },
};
