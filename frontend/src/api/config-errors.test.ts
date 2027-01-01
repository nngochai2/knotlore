import { describe, expect, it } from "vitest";

import { configErrorMessage } from "@/api/configs";
import { ApiError } from "@/api/http";

describe("configErrorMessage", () => {
  it("shows the message of a refused pick, not the response", () => {
    const refused = new ApiError(422, { detail: { error_code: "pick_refused", message: "Pick another cell." } });
    expect(configErrorMessage(refused)).toBe("Pick another cell.");
  });
});
