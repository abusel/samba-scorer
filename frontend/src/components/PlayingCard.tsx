import type { Rank, Suit } from "../api/types";
import { isRed, SUIT_GLYPH } from "../lib/cards";
import { cx } from "./ui";

const SIZES = {
  sm: { w: 50, h: 72, rank: 13, pip: 10, center: 22, inset: 6 },
  md: { w: 60, h: 86, rank: 14, pip: 11, center: 24, inset: 6 },
  lg: { w: 84, h: 120, rank: 16, pip: 12, center: 32, inset: 8 },
} as const;

export function PlayingCard({ rank, suit, size = "md", className, style, ring }: {
  rank: Rank;
  suit: Suit | null;
  size?: keyof typeof SIZES;
  className?: string;
  style?: React.CSSProperties;
  /** "found" = red outline (design), "unsure" = amber double ring. */
  ring?: "found" | "unsure";
}) {
  const s = SIZES[size];
  const joker = rank === "JOKER";
  const pip = suit ? SUIT_GLYPH[suit] : "★";
  return (
    <div
      className={cx("absolute rounded-md border border-line bg-white font-serif shadow-card", isRed(suit) ? "text-heart" : "text-ink", className)}
      style={{
        width: s.w,
        height: s.h,
        boxShadow:
          ring === "found"
            ? "0 0 0 2px #D7263D, 0 14px 24px -12px rgba(0,0,0,0.8)"
            : ring === "unsure"
              ? "0 0 0 2px #FFFFFF, 0 0 0 4px #F59E0B, 0 14px 24px -12px rgba(0,0,0,0.8)"
              : undefined,
        ...style,
      }}
    >
      <div
        className="absolute flex flex-col items-center gap-px leading-none"
        style={{ left: s.inset, top: s.inset }}
      >
        <span className="font-bold" style={{ fontSize: joker ? s.rank - 4 : rank === "10" ? s.rank - 1 : s.rank, letterSpacing: rank === "10" ? "-0.04em" : undefined }}>
          {joker ? "JK" : rank}
        </span>
        <span style={{ fontSize: s.pip }}>{pip}</span>
      </div>
      <div className="absolute inset-0 flex items-center justify-center" style={{ fontSize: s.center }}>
        {pip}
      </div>
    </div>
  );
}

export function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <span
        aria-hidden="true"
        className="flex size-[30px] items-center justify-center rounded-lg border border-line bg-white text-[17px] leading-none text-heart"
      >
        {SUIT_GLYPH.hearts}
      </span>
      <span className="font-serif text-lg font-bold tracking-[-0.01em]">Samba Score</span>
    </div>
  );
}
