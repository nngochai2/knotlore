import { describe, expect, it } from "vitest";

import { readPattern } from "@/lib/pattern-reading";

describe("a plain reading of a rule's pattern", () => {
  // The patterns in the default rules, the sample configs and what "Suggest" writes.
  it.each([
    [String.raw`^REQ[-\s]*(\d+)$`, "REQ-123"],
    [String.raw`\bREQ[-\s]?(\d+)\b`, "REQ-123"],
    [String.raw`\bBR[-\s]?(\d+)\b`, "BR-123"],
    [String.raw`^BR\s*(\d+)$`, "BR 123"],
    [String.raw`^BR[-\s]*(\d+)$`, "BR-123"],
    [String.raw`\bVW_[A-Z_]+\b`, "VW_…"],
    [String.raw`\bapi\b|\binterface\b|\bintegration\b`, "api or interface or integration"],
    [String.raw`\breport\b|\bdashboard\b`, "report or dashboard"],
    [String.raw`\bbatch\s*job\b|\bschedule[dr]?\b`, "batch job or schedule(d/r)"],
    [String.raw`\bjava\b|\brest[\s\-]?api\b|\bmicroservice\b`, "java or rest-api or microservice"],
    [String.raw`"([^"]{3,60})"`, '"…"'],
    [String.raw`\bData\ Model\b`, "Data Model"],
    [String.raw`(?:US|BR)-\d{4}`, "US-1234 or BR-1234"],
    // ID prefixes, as "Suggest" writes them (#184).
    [String.raw`^(?:FR)[-.\s]*\d+(?:[._‐‑-]\d+)*[a-z]?$`, "FR-123"],
    [String.raw`^(?P<prefix>BR|FR|NFR)[-\s]*(?P<number>\d+)$`, "BR-123, FR-123 or NFR-123"],
    [String.raw`^(?:(?P<prefix>FR|BR)[-\s]*(?P<number>\d{1,6})|(?:FR\-APP|FR|BR)[-\s]*\d+(?:[._‐‑-]\d+)*[a-z]?)$`, "FR-123, BR-123 or FR-APP-123"],
    [String.raw`^(?:FR[-\s]*(\d{1,6})|(?:FR)[-\.\s]*\d+(?:[._‐‑-]\d+)*[a-z]?)$`, "FR-123"],
    [String.raw`^(?:SRS\-AGT|FR)[-_\s]*\d+(?:[._‐‑-]\d+)*[a-z]?$`, "SRS-AGT-123 or FR-123"],
  ])("reads %s as %s", (pattern, reading) => {
    expect(readPattern(pattern)).toBe(reading);
  });

  it.each([String.raw`(?<=x)y`, String.raw`\p{L}+`, "(unclosed", "[unclosed", ""])(
    "doesn't guess at %s",
    (pattern) => {
      expect(readPattern(pattern)).toBeNull();
    },
  );
});
