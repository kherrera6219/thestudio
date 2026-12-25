import { describe, expect, it } from "vitest";
import { isConsolePage, isWebLink } from "./links";

const HOME = "http://localhost:51234";

describe("isConsolePage", () => {
  it.each([HOME, `${HOME}/settings`, `${HOME}/api/gateway/v1/x?y=1`])("accepts %s", (url) => {
    expect(isConsolePage(url, HOME)).toBe(true);
  });

  it.each([
    "http://localhost.evil.example/",
    "http://localhost@evil.example/",
    "http://localhost:51234@evil.example/",
    "http://localhost:9999/",
    "https://localhost:51234/",
    "file:///C:/Users/me/page.html",
    "about:blank",
    "not an address",
  ])("refuses %s", (url) => {
    expect(isConsolePage(url, HOME)).toBe(false);
  });

  it("refuses everything before the console has an address", () => {
    expect(isConsolePage("http://localhost:51234/", "")).toBe(false);
  });
});

describe("isWebLink", () => {
  it("only hands web pages to the browser", () => {
    expect(isWebLink("https://ai.google.dev/terms")).toBe(true);
    expect(isWebLink("ms-settings:privacy")).toBe(false);
    expect(isWebLink("file:///C:/Windows/System32/calc.exe")).toBe(false);
    expect(isWebLink("")).toBe(false);
  });
});
