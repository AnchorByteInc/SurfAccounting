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
