import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { TeamTotals } from "../../api/types";
import { Share } from "../../components/icons";
import { BackButton, Button, cx, Em, ErrorScreen, IconButton, Screen, Sheet, TopBar } from "../../components/ui";
import { fmt, playerName, signed, teamScore } from "../../lib/game";
import { useGameCtx } from "./context";

const ROWS: { key: keyof TeamTotals; label: string }[] = [
  { key: "sambas", label: "Sambas" },
  { key: "canastas", label: "Canastas" },
  { key: "melded_cards", label: "Melded cards" },
  { key: "going_out", label: "Going out" },
  { key: "perfect_30", label: "Perfect 30" },
  { key: "left_in_hand", label: "Left in hand" },
];

export default function Results() {
  const { game, draft, resetDraft } = useGameCtx();
  const navigate = useNavigate();
  const n = Number(useParams().handNumber);
  const hand = game.hands[n - 1];
  const [copied, setCopied] = useState(false);

  if (!hand) return <ErrorScreen message={`Hand ${n} hasn't been scored yet.`} to={`/games/${game.id}/deal`} />;

  const [a, b] = game.teams;
  const ta = hand.totals[a.id]!;
  const tb = hand.totals[b.id]!;
  const scores = [teamScore(game, 0), teamScore(game, 1)] as const;
  const winner = ta.total >= tb.total ? a : b;
  const leaderIdx = scores[0] >= scores[1] ? 0 : 1;
  const leader = game.teams[leaderIdx];
  const gameOver = scores[leaderIdx] >= game.target_score;
  const isLatest = n === game.hands.length;
  const editable = draft.submittedHand === n; // the photos/answers are still in memory

  const outName = playerName(game, hand.went_out_player_id);
  const shareText = `Samba hand ${n}: ${a.name} ${signed(ta.total)} (${fmt(scores[0])}), ${b.name} ${signed(tb.total)} (${fmt(scores[1])}).`;

  const share = async () => {
    try {
      if (navigator.share) await navigator.share({ title: "Samba Score", text: shareText });
      else {
        await navigator.clipboard.writeText(shareText);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      }
    } catch {
      /* user cancelled the share sheet */
    }
  };

  const dealNext = () => {
    resetDraft();
    navigate(gameOver ? "/" : `/games/${game.id}/deal`);
  };

  return (
    <Screen>
      <TopBar
        back={<BackButton to={editable ? `/games/${game.id}/score/questions` : `/games/${game.id}/deal`} />}
        title={`Hand ${n} · final`}
        right={
          <IconButton label={copied ? "Copied to clipboard" : "Share results"} onClick={share}>
            <Share />
          </IconButton>
        }
      />

      <div className="flex flex-col gap-2.5 px-6 pt-5">
        <p className="text-[13px] font-semibold text-accent-deep">
          {outName} went out{hand.went_out_with_samba ? " with a samba" : ""}
        </p>
        <h1 className="font-serif text-[32px] leading-[1.18] font-normal tracking-[-0.01em]">
          {gameOver && isLatest ? (
            <>
              <Em>{leader.name}</Em> wins the game.
            </>
          ) : (
            <>
              <Em>{winner.name}</Em> takes the hand.
            </>
          )}
        </h1>
      </div>

      <div className="grid grid-cols-2 gap-3 px-6 pt-[22px]">
        <ScoreCard name={a.name} total={scores[0]} delta={ta.total} target={game.target_score} side={0} highlight={winner.id === a.id} />
        <ScoreCard name={b.name} total={scores[1]} delta={tb.total} target={game.target_score} side={1} highlight={winner.id === b.id} />
      </div>
      <p className="px-6 pt-3.5 pb-6 text-[13px] text-subtle">
        {gameOver
          ? `${leader.name} reached ${fmt(game.target_score)}.`
          : `${leader.name} needs ${fmt(game.target_score - scores[leaderIdx])} more to reach ${fmt(game.target_score)}.`}
      </p>

      <Sheet className="gap-2.5 pt-[22px]">
        <div className="flex items-center justify-between">
          <h2 className="font-serif text-lg font-bold">Hand breakdown</h2>
          {editable && (
            <Link
              to={`/games/${game.id}/score/questions`}
              className="flex h-11 items-center px-1 text-[13px] font-semibold text-accent-deep no-underline hover:text-ink"
            >
              Edit
            </Link>
          )}
        </div>

        <table className="w-full border-collapse text-sm tabular-nums">
          <thead>
            <tr>
              <th scope="col" className="pb-2">
                <span className="sr-only">Category</span>
              </th>
              <th scope="col" className="w-[84px] truncate pb-2 text-right text-xs font-semibold text-subtle">
                {a.name}
              </th>
              <th scope="col" className="w-[84px] truncate pb-2 text-right text-xs font-semibold text-subtle">
                {b.name}
              </th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map(({ key, label }) => (
              <tr key={key} className="border-t border-line-soft">
                <th scope="row" className="py-2.5 text-left font-normal">
                  {label}
                </th>
                <Cell v={ta[key]} />
                <Cell v={tb[key]} />
              </tr>
            ))}
            <tr className="border-t-2 border-ink">
              <th scope="row" className="pt-3 text-left font-bold">
                Hand total
              </th>
              <td className="pt-3 text-right font-bold">{fmt(ta.total)}</td>
              <td className="pt-3 text-right font-bold">{fmt(tb.total)}</td>
            </tr>
          </tbody>
        </table>

        <div className="mt-auto pt-4">
          {isLatest ? (
            <Button onClick={dealNext}>{gameOver ? "Back to start" : `Deal hand ${n + 1}`}</Button>
          ) : (
            <Button onClick={() => navigate(`/games/${game.id}/deal`)}>Back to the game</Button>
          )}
        </div>
      </Sheet>
    </Screen>
  );
}

function Cell({ v }: { v: number }) {
  return (
    <td className={cx("py-2.5 text-right", v === 0 ? "text-subtle" : v < 0 && "text-accent-deep")}>
      {v === 0 ? "–" : v < 0 ? `−${fmt(-v)}` : fmt(v)}
    </td>
  );
}

function ScoreCard({ name, total, delta, target, side, highlight }: {
  name: string;
  total: number;
  delta: number;
  target: number;
  side: 0 | 1;
  highlight: boolean;
}) {
  const pct = Math.max(0, Math.min(100, (total / target) * 100));
  // The hand's winner gets the dark card; team colour stays on the dot and bar.
  const mark = side === 0 ? "bg-accent" : "bg-taupe";
  return (
    <div
      className={cx(
        "flex min-w-0 flex-col gap-2 rounded-xl border p-3.5",
        highlight ? "border-ink bg-ink text-white shadow-dark" : "border-line bg-white",
      )}
    >
      <span className="flex min-w-0 items-center gap-2 text-[13px] font-semibold">
        <span aria-hidden="true" className={cx("size-2.5 shrink-0 rounded-full", mark)} />
        <span className="truncate">{name}</span>
      </span>
      <span className="font-serif text-[30px] leading-none font-bold tracking-[-0.01em] tabular-nums">{fmt(total)}</span>
      <span className={cx("text-xs font-semibold tabular-nums", highlight ? "text-accent-on-ink" : "text-subtle")}>
        {signed(delta)} this hand
      </span>
      <div
        role="img"
        aria-label={`${fmt(total)} of ${fmt(target)}`}
        className={cx("mt-1 h-1.5 overflow-hidden rounded-full", highlight ? "bg-white/16" : "bg-soft")}
      >
        <div className={cx("h-1.5 rounded-full", mark)} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
