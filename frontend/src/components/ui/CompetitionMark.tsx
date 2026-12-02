/**
 * Original competition mark: a floodlit stadium roof arcing over a single four-point star. It
 * identifies the competition without using UEFA's logo or starball artwork.
 */
export default function CompetitionMark({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={`shrink-0 ${className}`} fill="none">
      <path d="M3.5 13.5a8.5 8.5 0 0 1 17 0" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <path d="M6.5 13.5a5.5 5.5 0 0 1 11 0" stroke="currentColor" strokeOpacity="0.45" strokeWidth="1.2" strokeLinecap="round" />
      <path d="M12 11.2l1.05 3.75L16.8 16l-3.75 1.05L12 20.8l-1.05-3.75L7.2 16l3.75-1.05z" fill="currentColor" />
    </svg>
  );
}
