import { describe, it, expect } from "vitest";
import { apiErrorMessage, fieldErrors } from "../apiErrors";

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

  it("reports the transport error when the request never reached the API", () => {
    expect(apiErrorMessage({ message: "Network Error" })).toBe("Network Error");
  });

  it("falls back when the response carries nothing usable", () => {
    expect(apiErrorMessage(axiosError({}, 500), "Failed to save.")).toBe(
      "Failed to save.",
    );
  });
});
