/**
 * Which photo a player portrait tries, in order: the local-only UEFA studio portrait (when the backend
 * serves one), then Sport5's cut-out. The component moves down the list when a photo fails to load or a
 * studio photo is too small, and shows a silhouette when the list runs out.
 */

// Sport5 sends its site root as the image of players who have no photo.
export function hasPhoto(url: string | null | undefined): url is string {
  if (!url) return false;
  try {
    const { pathname } = new URL(url);
    return /\.(png|jpe?g|gif|webp)$/i.test(pathname);
  } catch {
    return false;
  }
}

export type Photo = { url: string; kind: "studio" | "cutout" };

export function photoSources(portrait: string | null | undefined, src: string | null | undefined): Photo[] {
  const sources: Photo[] = [];
  if (hasPhoto(portrait)) sources.push({ url: portrait, kind: "studio" });
  if (hasPhoto(src) && src !== portrait) sources.push({ url: src, kind: "cutout" });
  return sources;
}

/** A studio photo smaller than this gives way to the Sport5 cut-out (a few UEFA photos are 75×75). */
export const MIN_STUDIO_SIDE = 150;

export function isLowResStudio(photo: Photo | null, width: number, height: number): boolean {
  return photo?.kind === "studio" && Math.min(width, height) < MIN_STUDIO_SIDE;
}
