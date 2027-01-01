import { describe, expect, it } from "vitest";

import { configErrorMessage, folderPreviewError } from "@/api/configs";
import { ApiError } from "@/api/http";

describe("configErrorMessage", () => {
  it("shows the message of a refused pick, not the response", () => {
    const refused = new ApiError(422, { detail: { error_code: "pick_refused", message: "Pick another cell." } });
    expect(configErrorMessage(refused)).toBe("Pick another cell.");
  });
});

describe("a folder error about uploaded files", () => {
  it("doesn't say where the server keeps them", () => {
    for (const path of [`/data/uploads/${"a1".repeat(16)}`, `C:\\data\\uploads\\${"a1".repeat(16)}`]) {
      const error = new ApiError(422, { detail: { error_code: "empty_source", message: `Found no documents in '${path}'.` } });

      expect(folderPreviewError(error)?.message).toBe("Found no documents in this source's uploaded files.");
    }
  });
});
