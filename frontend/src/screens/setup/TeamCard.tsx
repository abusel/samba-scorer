import { initial } from "../../lib/game";
import { cx } from "../../components/ui";

/** Live preview of the team being named, shown above the form. */
export function TeamCard({ name, pair, score, side }: { name: string; pair: string; score: string; side: 0 | 1 }) {
  return (
    <div
      className={cx(
        "mx-6 mb-6 flex items-center gap-3.5 rounded-xl border p-4",
        side === 0 ? "border-ink bg-ink text-white shadow-dark" : "border-line bg-white",
      )}
    >
      <span
        aria-hidden="true"
        className={cx(
          "flex size-[52px] shrink-0 items-center justify-center rounded-full font-serif text-xl font-bold",
          side === 0
            ? "bg-accent text-white"
            : "bg-soft text-ink",
        )}
      >
        {initial(name)}
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-1.5">
        <span className="truncate font-serif text-[22px] leading-[1.1] font-bold">{name}</span>
        <span className={cx("truncate text-[13px]", side === 0 ? "text-on-ink" : "text-subtle")}>{pair}</span>
      </span>
      <span className="flex flex-col items-end gap-1.5">
        <span className="text-lg font-semibold tabular-nums">{score || "0"}</span>
        <span className={cx("text-xs", side === 0 ? "text-on-ink" : "text-subtle")}>points</span>
      </span>
    </div>
  );
}
