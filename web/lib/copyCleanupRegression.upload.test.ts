/**
 * @vitest-environment jsdom
 */
import { createElement } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { upload } from "@vercel/blob/client";
import { UploadForm } from "@/components/UploadForm";
import { PrinterStatusProvider } from "@/components/PrinterStatusProvider";
import { DEFAULT_SITE_LEGAL } from "@/lib/siteLegal";

const STATION_START_SNIPPET = "start it from the station laptop in Bambu Farm Manager";
const LABEL_TOKEN = "abcdefghijklmnopqrstuvwxyz01234567";

vi.mock("@vercel/blob/client", () => ({
  upload: vi.fn().mockResolvedValue({ url: "https://example.com/blob" }),
}));

function miniGcode3mfFile(): File {
  const bytes = new Uint8Array([0x50, 0x4b, 0x03, 0x04]);
  const file = new File([bytes], "widget.gcode.3mf", { type: "application/octet-stream" });
  file.slice = () =>
    ({
      arrayBuffer: async () =>
        bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
    }) as Blob;
  return file;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("copy cleanup regression — student self-start at station laptop", () => {
  it("UploadForm success message tells students to start from station laptop in Bambu Farm Manager", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/upload/label-token")) {
        return Response.json({ label_token: LABEL_TOKEN });
      }
      if (url.includes("/api/printers")) {
        return Response.json([], { status: 200 });
      }
      throw new Error(`unexpected fetch: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      createElement(
        PrinterStatusProvider,
        null,
        createElement(UploadForm, {
          uploadLegal: {
            showUploadResearchNotice: false,
            labShortName: DEFAULT_SITE_LEGAL.labShortName,
            studentIdLabel: DEFAULT_SITE_LEGAL.studentIdLabel,
            studentIdFieldHint: DEFAULT_SITE_LEGAL.studentIdFieldHint,
          },
        }),
      ),
    );

    fireEvent.change(screen.getByLabelText("NetID"), { target: { value: "ab1234" } });
    const fileInput = screen.getByLabelText("Sliced file (.gcode.3mf)") as HTMLInputElement;
    fireEvent.change(fileInput, { target: { files: [miniGcode3mfFile()] } });

    await act(async () => {
      fireEvent.submit(screen.getByRole("button", { name: "Submit print" }).closest("form")!);
    });

    await waitFor(() => {
      expect(screen.getByText(new RegExp(STATION_START_SNIPPET, "i"))).toBeTruthy();
    });
    expect(screen.getByText(/Sent "widget\.gcode\.3mf" to the lab/i)).toBeTruthy();
  });

  it("uploads with pathname target segment any", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/upload/label-token")) {
        return Response.json({ label_token: LABEL_TOKEN });
      }
      if (url.includes("/api/printers")) {
        return Response.json([], { status: 200 });
      }
      throw new Error(`unexpected fetch: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      createElement(
        PrinterStatusProvider,
        null,
        createElement(UploadForm, {
          uploadLegal: {
            showUploadResearchNotice: false,
            labShortName: DEFAULT_SITE_LEGAL.labShortName,
            studentIdLabel: DEFAULT_SITE_LEGAL.studentIdLabel,
            studentIdFieldHint: DEFAULT_SITE_LEGAL.studentIdFieldHint,
          },
        }),
      ),
    );

    fireEvent.change(screen.getByLabelText("NetID"), { target: { value: "ab1234" } });
    const fileInput = screen.getByLabelText("Sliced file (.gcode.3mf)") as HTMLInputElement;
    fireEvent.change(fileInput, { target: { files: [miniGcode3mfFile()] } });

    await act(async () => {
      fireEvent.submit(screen.getByRole("button", { name: "Submit print" }).closest("form")!);
    });

    await waitFor(() => {
      expect(vi.mocked(upload)).toHaveBeenCalled();
    });
    const pathname = vi.mocked(upload).mock.calls[0]?.[0];
    expect(pathname).toBe("incoming/ab1234__any__widget.gcode.3mf");
  });
});