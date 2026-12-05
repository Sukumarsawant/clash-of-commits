import type { CSSProperties, ReactNode } from "react";

/** Fades and lifts its children in as they scroll into view. Pure CSS (scroll-driven animation): no script, and
 *  browsers without support simply show the content. `delay` (ms) staggers neighbours. */
export default function Reveal({
  children,
  delay = 0,
  className = "",
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
}) {
  return (
    <div className={`reveal ${className}`} style={{ "--i": Math.round(delay / 80) } as CSSProperties}>
      {children}
    </div>
  );
}
