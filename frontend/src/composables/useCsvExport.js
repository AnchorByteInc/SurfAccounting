/**
 * Exporting the screen's list or report as a file (M-22).
 *
 * The request, the parameters and the filename all belong to the screen, and the
 * screen hands them here; what this owns is the one thing every screen would
 * otherwise repeat: the in-flight flag and the refusal. `utils/export.js` does the
 * download itself, so the file is always the same filtered query the list is.
 *
 * The state exists because a second click while the file is being built would
 * start a second download of the same figures. The caller reflects it through
 * `disabled` on the menu entry, which is also how a report that has nothing to
 * export yet keeps the entry out of the menu.
 *
 * Each source may be a plain value, a ref/computed, or a getter. A getter is what
 * a screen with filters wants: the parameters are read when the entry is pressed,
 * not when the screen was rendered.
 */

import { ref, unref } from "vue";
import { blobErrorMessage } from "../utils/apiErrors";
import { downloadCsv } from "../utils/export";

/** A source that may be a value, a ref or a getter, read now. */
const read = (source) =>
  typeof source === "function" ? source() : unref(source);

/**
 * `request`, `params` and `filename` as `downloadCsv` takes them, plus the busy
 * flag that keeps a second press from starting a second download.
 */
export function useCsvExport({ request, params = {}, filename } = {}) {
  const busy = ref(false);

  const exportCsv = async () => {
    if (busy.value) return;
    busy.value = true;
    try {
      await downloadCsv(request, read(params) || {}, read(filename));
    } catch (error) {
      // A failed download arrives as a Blob too, so its message has to be read
      // back out of the body. There is nowhere in an action bar for a banner, and
      // the sentence is one line: it is shown the way the other download failures
      // on these screens are.
      console.error("Failed to export the list:", error);
      alert(
        await blobErrorMessage(error, "The export could not be downloaded."),
      );
    } finally {
      busy.value = false;
    }
  };

  return { busy, exportCsv };
}
