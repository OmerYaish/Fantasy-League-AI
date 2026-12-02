"use client";

import { useState, type SyntheticEvent } from "react";

import { isLowResStudio, photoSources, type Photo } from "@/lib/portraits";

/**
 * Passport-framed portrait (5:6). Two kinds of photo reach it: Sport5's small (mostly 93×89) transparent
 * cut-outs, and — locally, when the UEFA portrait mapping exists — UEFA's 324×324 studio photos on a
 * white ground. The UEFA photo is tried first; if it fails to load or turns out low-resolution, the Sport5
 * photo is used, and players with neither get a neutral silhouette, never a made-up face.
 */

/** The first photo that loads; moves on when one fails or a studio photo proves too small. */
function usePhoto(sources: Photo[]) {
  const key = sources.map((s) => s.url).join("|");
  const [state, setState] = useState({ key, index: 0 });
  const index = state.key === key ? state.index : 0;
  const skip = () => setState({ key, index: index + 1 });
  const photo = sources[index] ?? null;
  const onLoad = (e: SyntheticEvent<HTMLImageElement>) => {
    const img = e.currentTarget;
    if (isLowResStudio(photo, img.naturalWidth, img.naturalHeight)) skip();
  };
  return { photo, onError: skip, onLoad };
}

function Silhouette() {
  return (
    <svg viewBox="0 0 50 60" aria-hidden className="h-full w-full text-ink-400/45">
      <circle cx="25" cy="22" r="10" fill="currentColor" />
      <path d="M5 60c1-12 9-19 20-19s19 7 20 19z" fill="currentColor" />
    </svg>
  );
}

/** Club crest shown as is, without a backing plate; a soft shadow keeps it off the ground. */
export function Crest({ src, size, className = "" }: { src: string | null | undefined; size: number; className?: string }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) return null;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
      style={{ width: size, height: size }}
      className={`object-contain drop-shadow-[0_1px_2px_rgba(0,0,0,0.6)] ${className}`}
    />
  );
}

/** A player's head and shoulders in light, for a player without a photo standing on the pitch. */
function StandingSilhouette() {
  return (
    <svg viewBox="0 0 50 60" aria-hidden className="h-full w-full">
      <defs>
        <linearGradient id="stand-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffffff" stopOpacity="0.55" />
          <stop offset="1" stopColor="#ffffff" stopOpacity="0.25" />
        </linearGradient>
      </defs>
      <circle cx="25" cy="21" r="10" fill="url(#stand-fill)" />
      <path d="M6 60c1-12 9-20 19-20s18 8 19 20z" fill="url(#stand-fill)" />
    </svg>
  );
}

export default function PlayerPortrait({
  src,
  portrait,
  clubLogo,
  size,
  framed = true,
  bare = false,
}: {
  /** Sport5's photo (transparent cut-out). */
  src: string | null;
  /** Local-only UEFA studio portrait, preferred when it loads at a usable size. */
  portrait?: string | null;
  clubLogo?: string | null;
  /** Frame width in px; omit to fill the parent's width. Height follows the 5:6 passport ratio. */
  size?: number;
  /** Hairline frame (on by default). */
  framed?: boolean;
  /**
   * On the pitch: a cut-out fills the 5:6 box from the top with its lower edge faded into the turf; a
   * studio photo, which has its own white ground, stands as a 6px-rounded portrait tile instead. Both
   * get a soft ground shadow.
   */
  bare?: boolean;
}) {
  const { photo, onError, onLoad } = usePhoto(photoSources(portrait, src));
  const badge = size ? Math.max(14, Math.round(size * 0.34)) : 18;

  if (bare) {
    return (
      <div className="relative shrink-0" style={size ? { width: size } : { width: "100%" }}>
        <span aria-hidden className="absolute inset-x-[8%] bottom-[-6%] h-[18%] rounded-[50%] bg-black/55 blur-[6px]" />
        <div className="relative aspect-[5/6] w-full">
          {photo?.kind === "studio" ? (
            // UEFA studio photo (local use only): a portrait tile, since its white ground cannot fade into the grass.
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={photo.url}
              src={photo.url}
              alt=""
              loading="lazy"
              decoding="async"
              onError={onError}
              onLoad={onLoad}
              className="h-full w-full rounded-[6px] object-cover object-top ring-1 ring-white/30"
            />
          ) : photo ? (
            // Sport5-hosted transparent cut-out, shown as delivered and anchored to the bottom.
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={photo.url}
              src={photo.url}
              alt=""
              loading="lazy"
              onError={onError}
              className="h-full w-full object-cover object-top [mask-image:radial-gradient(ellipse_62%_78%_at_50%_38%,#000_58%,transparent_100%)]"
            />
          ) : (
            <div className="flex h-full w-full items-end justify-center pt-[10%]">
              <StandingSilhouette />
            </div>
          )}
        </div>
        {clubLogo && <Crest src={clubLogo} size={badge} className="absolute bottom-0 -start-1" />}
      </div>
    );
  }

  return (
    <div className="relative shrink-0" style={size ? { width: size } : { width: "100%" }}>
      <div
        className={`aspect-[5/6] w-full overflow-hidden rounded-sm ${framed ? "ring-1 ring-white/25" : ""}`}
        style={{ backgroundImage: "linear-gradient(to bottom, #2b4a9c, #12245a)" }}
      >
        {photo ? (
          // UEFA studio photo or Sport5 cut-out, anchored to the top.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            key={photo.url}
            src={photo.url}
            alt=""
            loading="lazy"
            decoding="async"
            onError={onError}
            onLoad={onLoad}
            className="h-full w-full object-cover object-top"
          />
        ) : (
          <div className="flex h-full w-full items-end justify-center pt-[18%]">
            <Silhouette />
          </div>
        )}
      </div>
      {clubLogo && <Crest src={clubLogo} size={badge} className="absolute -bottom-1 -start-1.5" />}
    </div>
  );
}
