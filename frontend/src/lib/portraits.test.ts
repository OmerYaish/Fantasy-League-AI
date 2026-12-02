import { describe, expect, it } from "vitest";

import { hasPhoto, isLowResStudio, photoSources } from "./portraits";

const UEFA = "https://img.uefa.com/imgml/TP/players/1/2027/324x324/250076574.jpg?v=0.54";
const SPORT5 = "https://www.sport5.co.il/Files/2/195242.png";

describe("photoSources", () => {
  it("tries the UEFA portrait first, then the Sport5 photo", () => {
    expect(photoSources(UEFA, SPORT5)).toEqual([
      { url: UEFA, kind: "studio" },
      { url: SPORT5, kind: "cutout" },
    ]);
  });

  it("keeps the Sport5 photo when there is no UEFA portrait", () => {
    expect(photoSources(null, SPORT5)).toEqual([{ url: SPORT5, kind: "cutout" }]);
    expect(photoSources(undefined, SPORT5)).toEqual([{ url: SPORT5, kind: "cutout" }]);
  });

  it("is empty for a player with no photo at all (silhouette)", () => {
    expect(photoSources(null, "https://www.sport5.co.il/")).toEqual([]);
    expect(hasPhoto("https://www.sport5.co.il/")).toBe(false);
  });
});

describe("isLowResStudio", () => {
  it("rejects small studio photos only", () => {
    expect(isLowResStudio({ url: UEFA, kind: "studio" }, 75, 75)).toBe(true);
    expect(isLowResStudio({ url: UEFA, kind: "studio" }, 324, 324)).toBe(false);
    expect(isLowResStudio({ url: SPORT5, kind: "cutout" }, 93, 89)).toBe(false);
  });
});
