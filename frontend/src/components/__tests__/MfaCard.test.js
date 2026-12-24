import { mount, flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { describe, it, expect, vi, beforeEach } from "vitest";
import MfaCard from "../MfaCard.vue";
import { useAuthStore } from "../../stores/auth";
import mfaService from "../../services/mfaService";

vi.mock("../../services/mfaService");

const ENROLMENT = {
  secret: "ABCDEFGHIJKLMNOP",
  otpauth_uri: "otpauth://totp/Surf%3Aada?secret=ABCDEFGHIJKLMNOP&issuer=Surf",
  issuer: "Surf Accounting",
  account: "ada",
  message:
    "Add this secret to your authenticator app, then confirm with the code it shows.",
};

const CONFIRMED = {
  message: "Two-factor authentication is on.",
  mfa_enabled: true,
  mfa_enrolled_at: "2026-03-01T10:00:00",
  recovery_codes: ["abcd-efghij", "klmn-opqrst"],
};

const mountCard = (user = { username: "ada", mfa_enabled: false }) => {
  const pinia = createPinia();
  setActivePinia(pinia);
  const authStore = useAuthStore();
  authStore.user = user;
  // The card re-reads the account after a change; a stub keeps that out of the test.
  authStore.fetchUser = vi.fn().mockResolvedValue(user);

  return {
    authStore,
    wrapper: mount(MfaCard, { global: { plugins: [pinia] } }),
  };
};

const buttonWith = (wrapper, text) =>
  wrapper.findAll("button").find((button) => button.text().includes(text));

describe("MfaCard.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("shows the factor as off, and what turning it on would do", () => {
    const { wrapper } = mountCard();

    expect(wrapper.find('[data-test="mfa-state"]').text()).toBe("Off");
    expect(wrapper.text()).toContain("authenticator app");
    expect(
      buttonWith(wrapper, "Turn on two-factor authentication"),
    ).toBeTruthy();
  });

  it("enrols, then shows the recovery codes once the code is confirmed", async () => {
    mfaService.enroll.mockResolvedValue({ data: ENROLMENT });
    mfaService.confirm.mockResolvedValue({ data: CONFIRMED });

    const { wrapper, authStore } = mountCard();

    await buttonWith(wrapper, "Turn on two-factor authentication").trigger(
      "click",
    );
    await flushPromises();

    // The secret is handed over in readable groups, and the URI as text: there is
    // no QR library in this project, so both have to be copyable by hand.
    expect(wrapper.find('[data-test="mfa-secret"]').text()).toBe(
      "ABCD EFGH IJKL MNOP",
    );
    expect(wrapper.find('[data-test="mfa-uri"]').text()).toContain(
      "otpauth://",
    );
    expect(wrapper.text()).toContain(ENROLMENT.message);

    await wrapper.find("#mfa-confirm-code").setValue("123456");
    await wrapper.find('[data-test="enrolment"] form').trigger("submit");
    await flushPromises();

    expect(mfaService.confirm).toHaveBeenCalledWith("123456");
    expect(wrapper.find('[data-test="mfa-state"]').text()).toBe("On");
    expect(authStore.fetchUser).toHaveBeenCalled();

    const codes = wrapper.find('[data-test="recovery-codes"]');
    expect(codes.text()).toContain("abcd-efghij");
    expect(codes.text()).toContain("klmn-opqrst");
    expect(codes.text()).toContain("will not be shown again");

    // Read once: dismissing them is the only way to close the warning, and there
    // is no call that brings them back.
    await buttonWith(wrapper, "I have stored them").trigger("click");
    expect(wrapper.find('[data-test="recovery-codes"]').exists()).toBe(false);
  });

  it("shows the API's sentence when the code is wrong, and stays off", async () => {
    mfaService.enroll.mockResolvedValue({ data: ENROLMENT });
    mfaService.confirm.mockRejectedValue({
      response: {
        status: 400,
        data: {
          message:
            "That code is not correct. Check the clock on the device and enter the code the app is showing now.",
        },
      },
    });

    const { wrapper } = mountCard();

    await buttonWith(wrapper, "Turn on two-factor authentication").trigger(
      "click",
    );
    await flushPromises();
    await wrapper.find("#mfa-confirm-code").setValue("000000");
    await wrapper.find('[data-test="enrolment"] form').trigger("submit");
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "That code is not correct",
    );
    expect(wrapper.find('[data-test="mfa-state"]').text()).toBe("Off");
    expect(wrapper.find('[data-test="recovery-codes"]').exists()).toBe(false);
  });

  it("turns the factor off only once the password has been given", async () => {
    mfaService.disable.mockResolvedValue({
      data: {
        message:
          "Two-factor authentication is off. Signing in asks for your password only.",
        mfa_enabled: false,
      },
    });

    const { wrapper } = mountCard({
      username: "ada",
      mfa_enabled: true,
      mfa_enrolled_at: "2026-03-01T10:00:00",
    });

    expect(wrapper.find('[data-test="mfa-state"]').text()).toBe("On");

    const turnOff = buttonWith(wrapper, "Turn off");
    expect(turnOff.attributes("disabled")).toBeDefined();

    await wrapper.find("#mfa-password").setValue("secret123");
    await turnOff.trigger("click");
    await flushPromises();

    expect(mfaService.disable).toHaveBeenCalledWith("secret123");
    expect(wrapper.find('[data-test="mfa-state"]').text()).toBe("Off");
  });

  it("replaces the recovery codes with the password, and shows the new set", async () => {
    mfaService.regenerateRecoveryCodes.mockResolvedValue({
      data: {
        message: "New recovery codes. The ones you had no longer work.",
        recovery_codes: ["newc-odeone"],
      },
    });

    const { wrapper } = mountCard({ username: "ada", mfa_enabled: true });

    await wrapper.find("#mfa-password").setValue("secret123");
    await buttonWith(wrapper, "New recovery codes").trigger("click");
    await flushPromises();

    expect(mfaService.regenerateRecoveryCodes).toHaveBeenCalledWith(
      "secret123",
    );
    expect(wrapper.find('[data-test="recovery-codes"]').text()).toContain(
      "newc-odeone",
    );
  });
});
