"use client";

import { useState } from "react";

/**
 * Passport-framed portrait (5:6). Sport5's photos are small (mostly 93×89 transparent cut-outs), so
 * they sit anchored to the top of the frame, covered but never stretched; players without a real photo
 * get a neutral silhouette, never a made-up face.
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
  clubLogo,
  size,
  framed = true,
  bare = false,
}: {
  src: string | null;
  clubLogo?: string | null;
  /** Frame width in px; omit to fill the parent's width. Height follows the 5:6 passport ratio. */
  size?: number;
  /** Hairline frame (on by default). */
  framed?: boolean;
  /**
   * On the pitch: no frame and no backing behind the photo. The photo fills the 5:6 box from the top and
   * its lower edge fades into the turf, so cut-outs and the few photos with their own background both
   * sit on the pitch instead of in a box; a soft shadow grounds them.
   */
  bare?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const photo = hasPhoto(src) && !failed ? src : null;
  const badge = size ? Math.max(14, Math.round(size * 0.34)) : 18;

  if (bare) {
    return (
      <div className="relative shrink-0" style={size ? { width: size } : { width: "100%" }}>
        <span aria-hidden className="absolute inset-x-[8%] bottom-[-6%] h-[18%] rounded-[50%] bg-black/55 blur-[6px]" />
        <div className="relative aspect-[5/6] w-full">
          {photo ? (
            // Sport5-hosted transparent cut-out, shown as delivered and anchored to the bottom.
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={photo}
              alt=""
              loading="lazy"
              onError={() => setFailed(true)}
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
          // Sport5-hosted; shown as delivered, anchored to the top.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={photo} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover object-top" />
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
