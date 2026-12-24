import { describe, it, expect } from "vitest";
import { choices, destination, providers } from "./modelRoutes";

describe("model connections", () => {
  it.each(choices)("keeps %s keys on their direct route", (id) => {
    const direct = destination(id, "key");
    expect(direct).toMatchObject({ account: false, saved: true, provider: id });
    expect(providers[id].direct).toBeTruthy();
  });
  it.each(choices)("selects an explicit OpenRouter route for %s", (id) => {
    expect(destination(id, "router")).toMatchObject({
      account: true,
      saved: false,
      provider: "openrouter",
    });
    expect(providers[id].route).toMatch(/^[a-zA-Z0-9._-]+\/[a-zA-Z0-9._-]+$/);
  });
  it("reserves ChatGPT plan credentials for the OpenAI account route", () => {
    expect(destination("openai", "chatgpt")).toMatchObject({
      provider: "chatgpt",
      account: true,
      saved: false,
    });
    expect(() => destination("claude", "chatgpt")).toThrow();
  });
});
