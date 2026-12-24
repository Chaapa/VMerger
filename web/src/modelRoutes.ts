export const providers = {
  openai: {
    name: "GPT",
    vendor: "OpenAI",
    direct: "gpt-5-mini",
    route: "openai/gpt-5-mini",
    frames: true,
  },
  claude: {
    name: "Claude",
    vendor: "Anthropic",
    direct: "claude-sonnet-4-6",
    route: "anthropic/claude-sonnet-4.6",
    frames: true,
  },
  gemini: {
    name: "Gemini",
    vendor: "Google",
    direct: "gemini-4-hydrogen",
    route: "google/gemini-4-hydrogen",
    frames: true,
  },
  grok: {
    name: "Grok",
    vendor: "xAI",
    direct: "grok-4.6",
    route: "x-ai/grok-4.6",
    frames: true,
  },
  deepseek: {
    name: "DeepSeek",
    vendor: "DeepSeek",
    direct: "deepseek-flash",
    route: "deepseek/deepseek-v4-flash",
    frames: false,
  },
  perplexity: {
    name: "Perplexity",
    vendor: "Perplexity Agent API",
    direct: "openai/gpt-5-mini",
    route: "perplexity/sonar",
    frames: false,
  },
  mistral: {
    name: "Mistral",
    vendor: "Mistral",
    direct: "mistral-small-latest",
    route: "mistralai/mistral-small-2603",
    frames: true,
  },
  openrouter: {
    name: "OpenRouter",
    vendor: "OpenRouter",
    direct: "openai/gpt-5-mini",
    route: "openai/gpt-5-mini",
    frames: true,
  },
};
export type Provider = keyof typeof providers;
export const choices = Object.keys(providers) as Provider[];
export type Method = "chatgpt" | "router" | "key";
export type CloudRoute = {
  choice: Provider;
  method: Method;
  model: string;
  profile: string;
};
export function destination(choice: Provider, method: Method) {
  if (method === "chatgpt") {
    if (choice !== "openai")
      throw new Error("ChatGPT sign-in is only available for GPT.");
    return {
      provider: "chatgpt",
      account: true,
      saved: false,
      name: "ChatGPT",
    };
  }
  if (method === "router")
    return {
      provider: "openrouter",
      account: true,
      saved: false,
      name: "OpenRouter",
    };
  return {
    provider: choice,
    account: false,
    saved: true,
    name: providers[choice].vendor,
  };
}
export function describe(route: CloudRoute) {
  const name = providers[route.choice].name;
  return route.method === "chatgpt"
    ? "ChatGPT"
    : route.method === "router" && route.choice !== "openrouter"
      ? name + " via OpenRouter"
      : name + " · " + (route.method === "key" ? "API key" : "Account");
}
export function restoreChoice(): CloudRoute | null {
  try {
    const r = JSON.parse(sessionStorage.getItem("vmerger.route") || "null");
    if (
      r &&
      choices.includes(r.choice) &&
      ["key", "chatgpt", "router"].includes(r.method) &&
      typeof r.model === "string" &&
      typeof r.profile === "string"
    ) {
      destination(r.choice, r.method);
      return r;
    }
  } catch {
    /* The browser may block session storage. */
  }
  return null;
}
export function rememberChoice(r: CloudRoute | null) {
  try {
    if (r)
      sessionStorage.setItem(
        "vmerger.route",
        JSON.stringify({
          choice: r.choice,
          method: r.method,
          model: r.model,
          profile: r.profile,
        }),
      );
    else sessionStorage.removeItem("vmerger.route");
  } catch {
    /* Keep the choice in this window. */
  }
}
