import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  __resetLabelTokenStoreForTests,
  labelTokenForPrint,
  saveUploadLabelToken,
  uploadMatchKeys,
} from "./labelTokenStorage";

const memory = new Map<string, string>();

beforeEach(() => {
  memory.clear();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => memory.get(k) ?? null,
    setItem: (k: string, v: string) => {
      memory.set(k, v);
    },
    removeItem: (k: string) => {
      memory.delete(k);
    },
  });
});

afterEach(() => {
  __resetLabelTokenStoreForTests();
  vi.unstubAllGlobals();
});

describe("labelTokenStorage", () => {
  it("stores and finds a token by upload match keys", () => {
    const token = "test-upload-label-token-value-32chars-ok";
    saveUploadLabelToken("ab123", "bracket.gcode.3mf", token);
    const print = {
      job_id: "job-1",
      filename: "bracket",
      subtask_name: "ab123_bracket",
      printer_name: "p",
      start_time: null,
      end_time: null,
      user_label: null,
      label_source: null,
      match_confidence: "exact",
    };
    expect(labelTokenForPrint(print)).toBe(token);
    expect(uploadMatchKeys("ab123", "bracket.gcode.3mf")[0]).toBe("ab123_bracket.gcode.3mf");
  });
});