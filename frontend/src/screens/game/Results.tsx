import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useRound, useSaveRound } from "../../api/hooks";
import type { Adjustment, Game, LineKind, Round, TeamKey, TeamScore } from "../../api/types";
import { Share } from "../../components/icons";
import {
  BackButton,
  Button,
  cx,
  Em,
  ErrorScreen,
  Field,
  IconButton,
  LoadingScreen,
  Note,
  Screen,
  Sheet,
  Spinner,
  TopBar,
} from "../../components/ui";
import { endLabel, fmt, playerName, signed } from "../../lib/game";
import { useGameCtx } from "./context";

const ROWS: { kinds: LineKind[]; label: string }[] = [
  { kinds: ["pile_bonus"], label: "Closed piles" },
  { kinds: ["red_threes"], label: "Red 3s" },
  { kinds: ["perfect_cut"], label: "Perfect cuts" },
  { kinds: ["going_out"], label: "Going out" },
  { kinds: ["table_cards"], label: "Cards on the table" },
  { kinds: ["rack_cards"], label: "Left in racks" },
  { kinds: ["adjustment"], label: "Adjustments" },
];

const sum = (t: TeamScore, kinds: LineKind[]) => t.lines.filter((l) => kinds.includes(l.kind)).reduce((s, l) => s + l.points, 0);

export default function Results() {
  const { game: ctxGame, draft, resetDraft } = useGameCtx();
  const n = Number(useParams().roundNumber);
  const round = useRound(ctxGame.id, n);

  if (round.isPending) return <LoadingScreen />;
  if (round.isError) return <ErrorScreen message={round.error.message} to={`/games/${ctxGame.id}/deal`} />;
  return <RoundResults round={round.data} editable={draft.savedRound === n} resetDraft={resetDraft} />;
}

function RoundResults({ round, editable, resetDraft }: { round: Round; editable: boolean; resetDraft: () => void }) {
  const navigate = useNavigate();
  const { game, number: n, score } = round;
  const [a, b] = game.teams;
  const [ta, tb] = score.teams;
  const [copied, setCopied] = useState(false);

  const isLatest = n === game.rounds.length;
  const gameOver = game.status === "finished";
  const roundWinner = ta.total === tb.total ? null : ta.total > tb.total ? a : b;
  const leader = game.leader ? (game.leader === "A" ? a : b) : null;
  const outName = round.went_out_player_id ? playerName(game, round.went_out_player_id) : null;
  const shareText = `Samba round ${n}: ${a.name} ${signed(ta.total)} (${fmt(a.score)}), ${b.name} ${signed(tb.total)} (${fmt(b.score)}).`;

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

  const next = () => {
    resetDraft();
    navigate(gameOver ? "/" : `/games/${game.id}/deal`);
  };

  return (
    <Screen>
      <TopBar
        back={<BackButton to={editable ? `/games/${game.id}/score/questions` : `/games/${game.id}/deal`} />}
        title={`Round ${n}${score.complete ? " · final" : ""}`}
        right={
          <IconButton label={copied ? "Copied to clipboard" : "Share results"} onClick={share}>
            <Share />
          </IconButton>
        }
      />

      <div className="flex flex-col gap-2.5 px-6 pt-5">
        <p className="text-[13px] font-semibold text-accent-deep">{outName ? `${outName} went out` : "Nobody went out"}</p>
        <h1 className="font-serif text-[32px] leading-[1.18] font-normal tracking-[-0.01em]">
          {gameOver && isLatest && leader ? (
            <>
              <Em>{leader.name}</Em> wins the game.
            </>
          ) : roundWinner ? (
            <>
              <Em>{roundWinner.name}</Em> takes the round.
            </>
          ) : (
            <>An even round.</>
          )}
        </h1>
      </div>

      <div className="grid grid-cols-2 gap-3 px-6 pt-[22px]">
        <ScoreCard game={game} teamIndex={0} delta={ta.total} highlight={roundWinner?.key === "A"} />
        <ScoreCard game={game} teamIndex={1} delta={tb.total} highlight={roundWinner?.key === "B"} />
      </div>
      <p className="px-6 pt-3.5 pb-6 text-[13px] text-subtle">{progressLine(game)}</p>

      <Sheet className="gap-3 pt-[22px]">
        <div className="flex items-center justify-between">
          <h2 className="font-serif text-lg font-bold">Round breakdown</h2>
          {editable && (
            <Link
              to={`/games/${game.id}/score/questions`}
              className="flex h-11 items-center px-1 text-[13px] font-semibold text-accent-deep no-underline hover:text-ink"
            >
              Edit
            </Link>
          )}
        </div>

        {!score.complete && (
          <Note>
            <span className="font-semibold">Not final yet.</span> Still unknown (counted as 0 for now):
            <ul className="list-disc pt-1 pl-4">
              {score.missing.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          </Note>
        )}
        {score.warnings.map((w) => (
          <Note key={w}>{w}</Note>
        ))}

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
            {ROWS.map(({ kinds, label }) => (
              <tr key={label} className="border-t border-line-soft">
                <th scope="row" className="py-2.5 text-left font-normal">
                  {label}
                </th>
                <Cell v={sum(ta, kinds)} />
                <Cell v={sum(tb, kinds)} />
              </tr>
            ))}
            <tr className="border-t-2 border-ink">
              <th scope="row" className="pt-3 text-left font-bold">
                Round total
              </th>
              <td className="pt-3 text-right font-bold">{fmt(ta.total)}</td>
              <td className="pt-3 text-right font-bold">{fmt(tb.total)}</td>
            </tr>
          </tbody>
        </table>

        <details className="rounded-xl border border-line px-4 py-3 text-sm">
          <summary className="cursor-pointer font-semibold">Every line</summary>
          {score.teams.map((t) => (
            <div key={t.key} className="pt-3">
              <p className="pb-1 text-xs font-semibold text-subtle">{t.name}</p>
              <ul className="flex flex-col">
                {t.lines.map((l, i) => (
                  <li key={i} className="flex justify-between gap-3 border-t border-line-soft py-1.5 tabular-nums">
                    <span>{l.label}</span>
                    <span className={cx(l.points < 0 && "text-accent-deep")}>{signed(l.points)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </details>

        <Adjustments round={round} />

        <div className="mt-auto pt-4">
          {isLatest ? (
            <Button onClick={next}>{gameOver ? "Back to start" : `Deal round ${n + 1}`}</Button>
          ) : (
            <Button onClick={() => navigate(`/games/${game.id}/deal`)}>Back to the game</Button>
          )}
        </div>
      </Sheet>
    </Screen>
  );
}

function progressLine(game: Game): string {
  const [a, b] = game.teams;
  const leader = game.leader === "A" ? a : game.leader === "B" ? b : null;
  if (game.status === "finished") return leader ? `${leader.name} wins, ${fmt(leader.score)} to ${fmt((leader === a ? b : a).score)}.` : "The game ends in a tie.";
  if (game.end.type === "rounds") {
    const left = game.end.rounds - game.rounds.length;
    return `${left} ${left === 1 ? "round" : "rounds"} to go (${endLabel(game).toLowerCase()}).`;
  }
  const target = game.end.target;
  const top = leader ?? a;
  return `${top.name} needs ${fmt(Math.max(0, target - top.score))} more to reach ${fmt(target)}.`;
}

/** Manual corrections, e.g. an unopened Foot, which isn't counted automatically. */
function Adjustments({ round }: { round: Round }) {
  const save = useSaveRound(round.game.id);
  const current = round.score.round.adjustments;
  const [team, setTeam] = useState<TeamKey>("A");
  const [points, setPoints] = useState("");
  const [note, setNote] = useState("");
  const value = Number(points.replace(/[^\d-]/g, ""));
  const valid = points.trim() !== "" && Number.isFinite(value) && value !== 0 && note.trim() !== "";

  const replace = (adjustments: Adjustment[]) => save.mutate({ number: round.number, body: { adjustments } });
  const name = (k: TeamKey) => round.game.teams.find((t) => t.key === k)?.name ?? k;

  return (
    <div className="flex flex-col gap-2.5 rounded-xl border border-line p-4">
      <span className="text-sm font-semibold">Adjustments</span>
      <span className="text-xs leading-[1.4] text-subtle">
        For anything the photos don't count, like cards left in an unopened foot.
      </span>
      {current.map((adj, i) => (
        <div key={i} className="flex items-center gap-2 text-sm tabular-nums">
          <span className="flex-1 truncate">
            {name(adj.team)}: {adj.note}
          </span>
          <span>{signed(adj.points)}</span>
          <button
            type="button"
            disabled={save.isPending}
            onClick={() => replace(current.filter((_, j) => j !== i))}
            className="h-9 px-2 text-[13px] font-semibold text-accent-deep hover:text-ink"
          >
            Remove
          </button>
        </div>
      ))}
      <form
        className="flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (!valid) return;
          replace([...current, { team, points: value, note: note.trim() }]);
          setPoints("");
          setNote("");
        }}
      >
        <div role="radiogroup" aria-label="Team" className="grid grid-cols-2 gap-1.5 rounded-[10px] bg-quiet p-1">
          {round.game.teams.map((t) => (
            <button
              key={t.key}
              type="button"
              role="radio"
              aria-checked={team === t.key}
              onClick={() => setTeam(t.key)}
              className={cx(
                "h-10 truncate rounded-lg border px-2 text-sm font-semibold",
                team === t.key ? "border-ink bg-ink text-white" : "border-transparent text-ink hover:bg-white",
              )}
            >
              {t.name}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <Field id="adj-points" label="Points" className="w-[110px] shrink-0" inputMode="numeric" placeholder="-60" value={points} onChange={(e) => setPoints(e.target.value)} />
          <Field id="adj-note" label="Why" className="flex-1" placeholder="Foot left unopened" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
        <Button type="submit" variant="ghost" className="h-11 text-sm" disabled={!valid || save.isPending}>
          {save.isPending ? <Spinner /> : "Add adjustment"}
        </Button>
        {save.isError && (
          <p role="alert" className="text-sm text-heart">
            {save.error.message}
          </p>
        )}
      </form>
    </div>
  );
}

function Cell({ v }: { v: number }) {
  return (
    <td className={cx("py-2.5 text-right", v === 0 ? "text-subtle" : v < 0 && "text-accent-deep")}>
      {v === 0 ? "–" : v < 0 ? `−${fmt(-v)}` : fmt(v)}
    </td>
  );
}

function ScoreCard({ game, teamIndex, delta, highlight }: { game: Game; teamIndex: 0 | 1; delta: number; highlight: boolean }) {
  const team = game.teams[teamIndex];
  const goal = game.end.type === "target" ? game.end.target : null;
  const pct = goal ? Math.max(0, Math.min(100, (team.score / goal) * 100)) : null;
  // The round's winner gets the dark card; team colour stays on the dot and bar.
  const mark = teamIndex === 0 ? "bg-accent" : "bg-taupe";
  return (
    <div
      className={cx(
        "flex min-w-0 flex-col gap-2 rounded-xl border p-3.5",
        highlight ? "border-ink bg-ink text-white shadow-dark" : "border-line bg-white",
      )}
    >
      <span className="flex min-w-0 items-center gap-2 text-[13px] font-semibold">
        <span aria-hidden="true" className={cx("size-2.5 shrink-0 rounded-full", mark)} />
        <span className="truncate">{team.name}</span>
      </span>
      <span className="font-serif text-[30px] leading-none font-bold tracking-[-0.01em] tabular-nums">{fmt(team.score)}</span>
      <span className={cx("text-xs font-semibold tabular-nums", highlight ? "text-accent-on-ink" : "text-subtle")}>
        {signed(delta)} this round
      </span>
      {pct !== null && (
        <div
          role="img"
          aria-label={`${fmt(team.score)} of ${fmt(goal!)}`}
          className={cx("mt-1 h-1.5 overflow-hidden rounded-full", highlight ? "bg-white/16" : "bg-soft")}
        >
          <div className={cx("h-1.5 rounded-full", mark)} style={{ width: `${pct}%` }} />
        </div>
      )}
    </div>
  );
}
