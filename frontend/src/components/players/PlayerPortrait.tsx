"use client";

import { useState } from "react";

/**
 * Head-and-shoulders portrait in a fixed frame. Sport5's photos are small (mostly 93×89 transparent
 * cut-outs), so they are shown at their framing (anchored to the top, never stretched) rather than
 * cropped further; players without a real photo get a neutral silhouette, never a made-up face.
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
    <svg viewBox="0 0 64 64" aria-hidden className="h-full w-full text-white/25">
      <circle cx="32" cy="24" r="11" fill="currentColor" />
      <path d="M10 64c1-13 10-21 22-21s21 8 22 21z" fill="currentColor" />
    </svg>
  );
}

export default function PlayerPortrait({
  src,
  clubLogo,
  size = 56,
  shape = "rounded",
}: {
  src: string | null;
  clubLogo?: string | null;
  size?: number;
  shape?: "rounded" | "circle";
}) {
  const [failed, setFailed] = useState(false);
  const [badgeFailed, setBadgeFailed] = useState(false);
  const photo = hasPhoto(src) && !failed ? src : null;
  const badge = Math.round(size * 0.38);

  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <div
        className={`h-full w-full overflow-hidden bg-gradient-to-b from-navy-600 to-navy-850 ring-1 ring-white/15 ${
          shape === "circle" ? "rounded-full" : "rounded-2xl"
        }`}
      >
        {photo ? (
          // Sport5-hosted; small originals are displayed as delivered (no upscaling beyond the frame).
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={photo}
            alt=""
            loading="lazy"
            onError={() => setFailed(true)}
            className="h-full w-full object-cover object-top"
          />
        ) : (
          <div className="flex h-full w-full items-end justify-center pt-[15%]">
            <Silhouette />
          </div>
        )}
      </div>
      {clubLogo && !badgeFailed && (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={clubLogo}
          alt=""
          loading="lazy"
          onError={() => setBadgeFailed(true)}
          style={{ width: badge, height: badge }}
          className="absolute -bottom-1 -start-1 rounded-full bg-white p-[2px] shadow ring-1 ring-black/20 object-contain"
        />
      )}
    </div>
  );
}
