import type { MetadataRoute } from "next";

/** A temporary evaluation site: nothing is indexed (pages and API responses also send X-Robots-Tag: noindex). */
export default function robots(): MetadataRoute.Robots {
  return { rules: { userAgent: "*", disallow: "/" } };
}
