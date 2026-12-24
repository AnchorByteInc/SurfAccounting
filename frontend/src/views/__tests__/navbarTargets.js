/**
 * The layout header's teleport targets, and a way to read the actions a view puts
 * in them.
 *
 * A view renders its `NavbarActions` into `#navbar-actions` (and a status pill into
 * `#navbar-title`), and Vue looks the target up when the view mounts. Mounting a
 * view on its own therefore needs those elements to exist first, or the teleport
 * has nowhere to go — which is what `installNavbarTargets` is for.
 *
 * Mounted that way the action bar is outside the wrapper's own element, so the
 * helpers here read it back out of the document rather than out of the wrapper.
 * That is also what a person sees: the Save and Cancel a view offers live in the
 * header, not at the foot of its form.
 */
import { flushPromises } from "@vue/test-utils";

//: The ids the header offers, matching `BaseLayout.vue`.
export const NAVBAR_TARGETS = ["navbar-actions", "navbar-title"];

//: The trigger of the bar's own overflow menu, which is the bar's furniture rather
//: than one of the view's actions.
const MENU_TRIGGER_TITLE = "More Actions";

/** Creates the header's targets. Calling it twice leaves one of each. */
export const installNavbarTargets = () => {
  NAVBAR_TARGETS.forEach((id) => {
    if (document.getElementById(id)) return;
    const target = document.createElement("div");
    target.id = id;
    document.body.appendChild(target);
  });
};

/** Removes them again, once every view teleporting into them has been unmounted. */
export const removeNavbarTargets = () => {
  NAVBAR_TARGETS.forEach((id) => document.getElementById(id)?.remove());
};

/**
 * The view's actions in the bar, in the order they are drawn: buttons and links,
 * without the overflow trigger.
 */
export const navbarActionElements = () =>
  Array.from(
    document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
  ).filter((element) => element.getAttribute("title") !== MENU_TRIGGER_TITLE);

/** The title of each action in the bar — which is its label unless it was given a
 * longer one. */
export const navbarActionTitles = () =>
  navbarActionElements().map((element) => element.getAttribute("title"));

/** The action in the bar carrying the given title. */
export const navbarAction = (title) =>
  navbarActionElements().find(
    (element) => element.getAttribute("title") === title,
  );

/** Clicks the action carrying the given title. */
export const clickNavbarAction = async (title) => {
  const action = navbarAction(title);
  if (!action) {
    throw new Error(
      `No action titled "${title}" in the bar: ${navbarActionTitles().join(", ")}`,
    );
  }
  action.click();
  await flushPromises();
};

/** Opens the bar's overflow menu and returns the labels it holds. */
export const openNavbarMenu = async () => {
  const trigger = Array.from(
    document.querySelectorAll("#navbar-actions button"),
  ).find((button) => button.getAttribute("title") === MENU_TRIGGER_TITLE);
  if (!trigger) throw new Error("The bar has no overflow menu");
  trigger.click();
  await flushPromises();
  return navbarMenuLabels();
};

/** The labels of the open overflow menu. */
export const navbarMenuLabels = () =>
  Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).map((item) => item.querySelector("span:last-child")?.textContent.trim());

/** Clicks the overflow menu entry with the given label. */
export const clickNavbarMenuItem = async (label) => {
  const item = Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).find((entry) => entry.textContent.includes(label));
  if (!item) {
    throw new Error(
      `No menu entry "${label}": ${navbarMenuLabels().join(", ")}`,
    );
  }
  item.click();
  await flushPromises();
};
