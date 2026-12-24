import { describe, it, expect } from "vitest";
import { apiErrorMessage, blobErrorMessage, fieldErrors } from "../apiErrors";

const axiosError = (data, status = 400) => ({
  response: { status, data },
  message: `Request failed with status code ${status}`,
});

describe("fieldErrors", () => {
  it("returns the per-field messages of a validation failure", () => {
    const error = axiosError({ email: ["Not a valid email address."] });

    expect(fieldErrors(error)).toEqual({
      email: ["Not a valid email address."],
    });
  });

  it("keeps every message of a field that broke several rules", () => {
    const error = axiosError({
      business_name: ["Shorter than minimum length 1.", "Not a valid string."],
    });

    expect(fieldErrors(error).business_name).toEqual([
      "Shorter than minimum length 1.",
      "Not a valid string.",
    ]);
  });

  it("ignores whole-response keys so they are not mistaken for fields", () => {
    const error = axiosError({
      message: "Email already exists",
      msg: "Email already exists",
      email: ["Email already exists"],
    });

    expect(fieldErrors(error)).toEqual({ email: ["Email already exists"] });
  });

  it("returns nothing for a failure that is not field specific", () => {
    expect(fieldErrors(axiosError({ msg: "Resource not found" }, 404))).toEqual(
      {},
    );
    expect(fieldErrors({ message: "Network Error" })).toEqual({});
    expect(fieldErrors(undefined)).toEqual({});
  });
});

describe("apiErrorMessage", () => {
  it("prefers the message the API sends for the whole request", () => {
    expect(
      apiErrorMessage(axiosError({ msg: "Resource not found" }, 404)),
    ).toBe("Resource not found");
    expect(apiErrorMessage(axiosError({ message: "No file part" }))).toBe(
      "No file part",
    );
  });

  it("summarises a pure validation payload", () => {
    const error = axiosError({ email: ["Not a valid email address."] });

    expect(apiErrorMessage(error)).toBe("Not a valid email address.");
  });

  it("replaces a transport failure with a sentence that can be acted on", () => {
    // What axios raises when the request never reached the API: a `request`,
    // no `response`, and a message written for a developer.
    const transportError = {
      isAxiosError: true,
      request: {},
      config: {},
      message: "Network Error",
    };

    expect(apiErrorMessage(transportError)).toBe(
      "The server could not be reached. Check your connection, then try again.",
    );
  });

  it("keeps the message of an error a service raised itself", () => {
    expect(apiErrorMessage(new Error("Unknown document kind 'quote'."))).toBe(
      "Unknown document kind 'quote'.",
    );
  });

  it("falls back when the response carries nothing usable", () => {
    expect(apiErrorMessage(axiosError({}, 500), "Failed to save.")).toBe(
      "Failed to save.",
    );
  });
});

describe("blobErrorMessage", () => {
  it("reads the message out of the JSON an error body was wrapped in", async () => {
    const error = {
      response: {
        status: 403,
        data: new Blob([
          JSON.stringify({ message: "Only administrators can export." }),
        ]),
      },
    };

    await expect(blobErrorMessage(error, "Failed to export.")).resolves.toBe(
      "Only administrators can export.",
    );
  });

  it("handles a failed download that is not a JSON body", async () => {
    const error = {
      response: { status: 502, data: new Blob(["<html>Bad gateway</html>"]) },
    };

    await expect(blobErrorMessage(error, "Failed to export.")).resolves.toBe(
      "Failed to export.",
    );
    await expect(
      blobErrorMessage(undefined, "Failed to export."),
    ).resolves.toBe("Failed to export.");
  });
});
