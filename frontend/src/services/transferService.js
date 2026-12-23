import api from "./api";

// Moving a whole database between environments: what this one holds, a snapshot
// of it, a dry run of a snapshot against this database, and the import itself.
export const transferService = {
  getSummary() {
    return api.get("/transfer/summary");
  },

  // The snapshot comes back as a file rather than JSON, so axios has to keep the
  // body a Blob instead of parsing it.
  exportSnapshot(params) {
    return api.get("/transfer/export", { params, responseType: "blob" });
  },

  previewSnapshot(file, mode) {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("mode", mode);
    return api.post("/transfer/preview", formData, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    });
  },

  // `confirm` repeats the mode: the API refuses an import whose destructive mode
  // was not restated in the body, so a stale or replayed request cannot apply one.
  importSnapshot(file, mode) {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("mode", mode);
    formData.append("confirm", mode);
    return api.post("/transfer/import", formData, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    });
  },
};
