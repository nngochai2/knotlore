import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/http";
import { duplicateInstanceId } from "@/api/instances";

describe("duplicateInstanceId", () => {
  it("reads the existing instance's id from a duplicate-instance 409 (#75)", () => {
    const error = new ApiError(409, {
      detail: { message: "An instance for 'docx' at '/data' ... already exists", existing_instance_id: "abc123" },
    });
    expect(duplicateInstanceId(error)).toBe("abc123");
  });

  it("is null for a 409 without an id, another status, or a non-API error", () => {
    expect(duplicateInstanceId(new ApiError(409, { detail: "already exists" }))).toBeNull();
    expect(duplicateInstanceId(new ApiError(409, { detail: { existing_instance_id: null } }))).toBeNull();
    expect(duplicateInstanceId(new ApiError(500, { detail: { existing_instance_id: "abc123" } }))).toBeNull();
    expect(duplicateInstanceId(new Error("boom"))).toBeNull();
  });
});
