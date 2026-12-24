import { describe, expect, it } from "vitest";
import { readResponse, durationLabel } from "./api";

describe("API feedback", () => {
  it("describes a service error without leaking raw HTML or reporting a JSON parser error", async () => {
    await expect(
      readResponse(new Response("<html>private path</html>", { status: 500 })),
    ).rejects.toThrow("Check Storage");
    await expect(
      readResponse(new Response("", { status: 413 })),
    ).rejects.toThrow("too large");
    await expect(readResponse(new Response("truncated"))).rejects.toThrow(
      "unreadable",
    );
  });
  it("keeps actionable server messages", async () => {
    await expect(
      readResponse(
        Response.json({ detail: "Clip exceeds 600 s" }, { status: 422 }),
      ),
    ).rejects.toThrow("Clip exceeds 600 s");
    await expect(readResponse(Response.json({ ok: true }))).resolves.toEqual({
      ok: true,
    });
  });
  it("keeps source and export times readable", () => {
    expect(durationLabel(599.8)).toBe("10:00");
    expect(durationLabel(1090.1)).toBe("18:10");
    expect(durationLabel(3601)).toBe("1:00:01");
  });
});
