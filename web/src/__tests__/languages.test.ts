import { beforeEach, describe, expect, it } from "vitest";
import {
  EXPERIMENTAL_LOCALES,
  LANGUAGE_REGISTRY,
  LOCALE_STORAGE_KEY,
  PRIORITY_LOCALES,
  applyDocumentLanguage,
  getLanguageEntry,
  loadSavedLocale,
  saveLocale,
} from "../languages";

describe("languages registry, RTL, and locale persistence", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.dir = "ltr";
    document.documentElement.lang = "en";
  });

  it("includes priority locales te-IN, hi-IN, en-IN with draft notice on Telugu & Hindi", () => {
    expect(PRIORITY_LOCALES.map((l) => l.locale)).toEqual(["te-IN", "hi-IN", "en-IN"]);
    expect(getLanguageEntry("te-IN").strings.draftNotice).toBeTruthy();
    expect(getLanguageEntry("hi-IN").strings.draftNotice).toBeTruthy();
    expect(getLanguageEntry("en-IN").strings.draftNotice).toBeNull();
  });

  it("registers all 12 experimental locales with experimental tier", () => {
    const expected = [
      "ta-IN",
      "kn-IN",
      "ml-IN",
      "mr-IN",
      "bn-IN",
      "gu-IN",
      "pa-IN",
      "ur-IN",
      "or-IN",
      "as-IN",
      "ne-NP",
      "sd-PK",
    ];
    expect(EXPERIMENTAL_LOCALES.map((l) => l.locale)).toEqual(expected);
    expect(EXPERIMENTAL_LOCALES.every((l) => l.tier === "experimental")).toBe(true);
    expect(LANGUAGE_REGISTRY.length).toBe(15);
  });

  it("applies RTL dir for ur-IN and sd-PK and LTR for te-IN/hi-IN/en-IN", () => {
    applyDocumentLanguage("ur-IN");
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ur-IN");

    applyDocumentLanguage("sd-PK");
    expect(document.documentElement.dir).toBe("rtl");

    applyDocumentLanguage("hi-IN");
    expect(document.documentElement.dir).toBe("ltr");
  });

  it("persists ONLY explicit locale under saathi.locale in localStorage", () => {
    expect(loadSavedLocale()).toBe("te-IN");
    saveLocale("hi-IN");
    expect(loadSavedLocale()).toBe("hi-IN");
    expect(Object.keys(window.localStorage)).toEqual([LOCALE_STORAGE_KEY]);

    saveLocale("xx-INVALID");
    expect(loadSavedLocale()).toBe("hi-IN");
  });
});
