import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import AuditLogView from "../AuditLogView.vue";
import auditService from "../../../services/auditService";
import {
  installNavbarTargets,
  removeNavbarTargets,
} from "../../__tests__/navbarTargets";

vi.mock("../../../services/auditService");

const ENTRIES = [
  {
    id: 12,
    actor: "ada",
    credential: "jwt",
    api_key_id: null,
    action: "update",
    entity: "invoices",
    entity_id: "7",
    changes: { status: ["draft", "approved"], total: ["100.0000", "120.0000"] },
    request_id: "req-1",
    source: "api",
    method: "PUT",
    path: "/api/invoices/7",
    ip: "127.0.0.1",
    created_at: "2026-03-02T10:00:00",
  },
  {
    id: 11,
    actor: "mcp-key",
    credential: "api-key",
    api_key_id: 3,
    action: "insert",
    entity: "bills",
    entity_id: "4",
    changes: null,
    request_id: "req-0",
    source: "mcp:create_bill",
    method: null,
    path: null,
    ip: null,
    created_at: "2026-03-01T09:00:00",
  },
];

const FACETS = {
  actors: ["ada", "mcp-key"],
  entities: ["bills", "invoices"],
  actions: ["insert", "update"],
  sources: ["api", "mcp:create_bill"],
};

const mountView = async () => {
  auditService.getEntries.mockResolvedValue({
    data: {
      entries: ENTRIES,
      total: 60,
      pages: 3,
      current_page: 1,
      per_page: 25,
    },
  });
  auditService.getFacets.mockResolvedValue({ data: FACETS });

  const wrapper = mount(AuditLogView);
  await flushPromises();
  return wrapper;
};

const lastParams = () => {
  const calls = auditService.getEntries.mock.calls;
  return calls[calls.length - 1][0];
};

describe("AuditLogView.vue", () => {
  beforeEach(() => {
    // The view puts its actions in the header, which is a teleport target rather
    // than part of its own markup.
    installNavbarTargets();
    vi.resetAllMocks();
  });

  afterEach(() => {
    removeNavbarTargets();
  });

  it("renders the entries the API answered with", async () => {
    const wrapper = await mountView();

    expect(wrapper.text()).toContain("ada");
    expect(wrapper.text()).toContain("invoices");
    expect(wrapper.text()).toContain("#7");
    expect(wrapper.text()).toContain("update");
    // The summary column names the fields that moved, without opening the row.
    expect(wrapper.text()).toContain("status, total");
    expect(wrapper.text()).toContain("mcp-key");
    expect(wrapper.text()).toContain("60 entries");
  });

  it("expands an entry into the before and after of each field", async () => {
    const wrapper = await mountView();

    // Nothing is expanded until it is asked for.
    expect(wrapper.find(".line-through").exists()).toBe(false);

    await wrapper
      .find('button[aria-label="Show the details of this entry"]')
      .trigger("click");

    const struck = wrapper.find(".line-through");
    expect(struck.text()).toBe("draft");

    const row = struck.element.closest("tr");
    expect(row.textContent).toContain("status");
    expect(row.textContent).toContain("approved");
    // Both sides of the second changed field, in the same expansion.
    expect(wrapper.text()).toContain("100.0000");
    expect(wrapper.text()).toContain("120.0000");

    // The request that made the change travels with the change itself.
    expect(wrapper.text()).toContain("req-1");
    expect(wrapper.text()).toContain("/api/invoices/7");
  });

  it("says so when an entry recorded no field changes", async () => {
    const wrapper = await mountView();

    // The second entry is an insert with no `changes` payload.
    const buttons = wrapper.findAll(
      'button[aria-label="Show the details of this entry"]',
    );
    await buttons[1].trigger("click");

    expect(wrapper.text()).toContain("No field changes were recorded");
  });

  it("asks the API again, from the first page, when a filter changes", async () => {
    const wrapper = await mountView();
    expect(lastParams()).toMatchObject({ page: 1, per_page: 25 });

    await wrapper.find("#audit-entity").setValue("invoices");
    await wrapper.find("#audit-entity").trigger("change");
    await flushPromises();

    expect(lastParams()).toMatchObject({ entity: "invoices", page: 1 });
    // Only the filters that were set are sent.
    expect(lastParams()).not.toHaveProperty("actor");
  });

  it("drops every filter when they are cleared", async () => {
    const wrapper = await mountView();

    await wrapper.find("#audit-actor").setValue("ada");
    await wrapper.find("#audit-actor").trigger("change");
    await flushPromises();
    expect(lastParams()).toMatchObject({ actor: "ada" });

    await wrapper
      .findAll("button")
      .find((button) => button.text() === "Clear")
      .trigger("click");
    await flushPromises();

    expect(lastParams()).toMatchObject({ page: 1, per_page: 25 });
    expect(lastParams()).not.toHaveProperty("actor");
  });

  it("sends the free-text search and the date range", async () => {
    const wrapper = await mountView();

    await wrapper.find("#audit-search").setValue("120.0000");
    await wrapper.find("#audit-start").setValue("2026-03-01");
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(lastParams()).toMatchObject({
      q: "120.0000",
      start_date: "2026-03-01",
    });
  });

  it("moves to another page without losing the filters", async () => {
    const wrapper = await mountView();

    await wrapper.find("#audit-action").setValue("update");
    await wrapper.find("#audit-action").trigger("change");
    await flushPromises();

    const pageTwo = wrapper
      .findAll("nav[aria-label='Pagination'] button")
      .find((button) => button.text() === "2");
    await pageTwo.trigger("click");
    await flushPromises();

    expect(lastParams()).toMatchObject({ action: "update", page: 2 });
  });

  it("shows the API's sentence when the trail cannot be read", async () => {
    auditService.getFacets.mockResolvedValue({ data: FACETS });
    auditService.getEntries.mockRejectedValue({
      response: {
        status: 403,
        data: { message: "Only an administrator can do this." },
      },
    });

    const wrapper = mount(AuditLogView);
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toBe(
      "Only an administrator can do this.",
    );
    expect(wrapper.text()).toContain("The trail could not be read");
  });
});
