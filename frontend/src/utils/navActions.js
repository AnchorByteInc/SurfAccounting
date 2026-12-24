/**
 * The actions a form's bar is built from.
 *
 * `NavbarActions.vue` decides how many of them stay inline and which fall into the
 * overflow menu; this module only says what they are. Keeping the builders here
 * means every form offers Save and Cancel in the same words, in the same order and
 * with the same icons — a document form and a settings form included.
 */

/**
 * The pair every editable form leads with.
 *
 * Save commits the form, so it is the primary action: the bar draws it first and
 * with its label. Cancel leaves without writing anything, and is drawn beside it
 * with its label too — a bare "×" is not a clear enough promise that nothing is
 * lost. Anything else the form can do (print, a lifecycle step, delete) is
 * appended after these two and folds into the overflow menu.
 */
export const saveCancelActions = ({
  onSave,
  onCancel,
  busy = false,
  canSave = true,
  saveLabel = "Save",
  cancelLabel = "Cancel",
}) => {
  const actions = [];

  if (canSave) {
    actions.push({
      key: "save",
      label: saveLabel,
      icon: "save",
      primary: true,
      disabled: busy,
      onClick: onSave,
    });
  }

  actions.push({
    key: "cancel",
    label: cancelLabel,
    icon: "close",
    showLabel: true,
    onClick: onCancel,
  });

  return actions;
};

/** A "Print" action that opens the document's printable page. */
export const printAction = (to) => ({
  key: "print",
  label: "Print",
  icon: "print",
  to,
});

/** A "Download PDF" action, which asks the API for its own rendering. */
export const downloadPdfAction = (onClick) => ({
  key: "pdf",
  label: "Download PDF",
  icon: "picture_as_pdf",
  onClick,
});

/**
 * The export of the screen's list or report as a file (M-22).
 *
 * It lives in the overflow menu rather than the bar, because an export is the
 * occasional step and an icon alone does not say whether it means "this page" or
 * "everything the filter matches". `menuOnly` says so on a wide screen too, where
 * the bar has room for another icon but not for the words that make it clear.
 *
 * `onClick` is the screen's `exportCsv` from `composables/useCsvExport`, and
 * `disabled` is that composable's `busy` flag or the screen's own "nothing to
 * export yet" (a report waiting for an account or a party to be chosen). A
 * disabled entry is left out of the menu rather than shown greyed.
 */
export const exportCsvAction = ({
  onClick,
  disabled = false,
  label = "Export CSV",
}) => ({
  key: "export-csv",
  label,
  icon: "download",
  menuOnly: true,
  disabled,
  onClick,
});
