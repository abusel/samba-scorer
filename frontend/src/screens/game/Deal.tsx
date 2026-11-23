import { useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { Button, cx, Em, Intro, Screen } from "../../components/ui";
import { fmt, listNames, playerById, roundLabel, seating, superSambaChoice, teamOf } from "../../lib/game";
import { useGameCtx } from "./context";
import { GameTopBar } from "./GameTopBar";

// Seat positions around the table, clockwise from the top (390px-wide stage).
const SEATS = [
  { left: 155, top: 0, w: 80 },
  { left: 302, top: 132, w: 72 },
  { left: 155, top: 254, w: 80 },
  { left: 16, top: 132, w: 72 },
];


export default function Deal() {
  const { game, draft, resetDraft } = useGameCtx();
  const navigate = useNavigate();
  const n = game.next_round;
  const [superSamba, setSuperSamba] = useState(() => superSambaChoice.get(game.id, n));

  if (game.status === "finished" && game.rounds.length > 0)
    return <Navigate to={`/games/${game.id}/rounds/${game.rounds.length}`} replace />;

  const dealer = playerById(game, game.next_dealer_id);
  const seats = seating(game);
  const pairs = game.teams.map((t) => listNames(t.players.map((p) => p.name)).replace(" and ", " across from "));
  const steps = [
    "Shuffle six decks together, jokers included.",
    "Deal each player a 15-card hand and a 15-card foot.",
    "Turn one card up to start the discard pile.",
    `Opening meld this round: ${fmt(game.next_initial_meld)} points.`,
  ];

  const toggleSuperSamba = (on: boolean) => {
    setSuperSamba(on);
    superSambaChoice.set(game.id, n, on);
  };

  const scoreRound = () => {
    // A draft left over from a round that's already been saved doesn't carry over.
    if (draft.savedRound !== null) resetDraft();
    navigate(`/games/${game.id}/score/perfect-30`);
  };

  return (
    <Screen>
      <GameTopBar back="/" right={<span className="whitespace-nowrap">{roundLabel(game, n).replace(`Round ${n} `, "")}</span>} />
      <Intro title={<>Shuffle up and <Em>deal</Em>.</>} className="pt-5 pb-0">
        {dealer.name} deals round {n}. Come back when someone goes out.
      </Intro>

      <div
        role="img"
        aria-label={`Seating: ${pairs.join(", ")}. ${dealer.name} is dealing.`}
        className="relative mx-auto h-[318px] w-[390px] max-w-full shrink-0"
      >
        <div className="absolute top-11 left-20 size-[230px] rounded-full border border-line bg-white shadow-card" />
        <div className="absolute top-[68px] left-[104px] size-[182px] rounded-full border border-dashed border-line" />
        {[0, 1, 2].map((i) => (
          <div
            key={i}
            className="absolute flex h-[72px] w-[50px] items-center justify-center rounded-md bg-ink font-serif text-xl text-on-ink italic"
            style={{
              left: 134 + i * 3,
              top: 122 - i * 3,
              boxShadow: `inset 0 0 0 4px #1A1A1A, inset 0 0 0 5px rgba(215,38,61,0.7)${i === 2 ? ", 0 12px 24px -10px rgba(0,0,0,0.8)" : ""}`,
            }}
          >
            {i === 2 ? "S" : null}
          </div>
        ))}
        <div className="absolute top-[116px] left-[200px] h-[72px] w-[50px] rotate-6 rounded-md border border-line bg-white font-serif text-ink shadow-card">
          <div className="absolute top-1.5 left-1.5 flex flex-col items-center gap-px leading-none">
            <span className="text-[13px] font-bold">7</span>
            <span className="text-[10px]">♣&#xFE0E;</span>
          </div>
          <div className="absolute inset-0 flex items-center justify-center text-[22px]">♣&#xFE0E;</div>
        </div>

        {seats.map((p, i) => {
          const s = SEATS[i]!;
          const side = teamOf(game, p.id).teamIndex;
          return (
            <div key={p.id} className="absolute flex flex-col items-center gap-1" style={{ left: s.left, top: s.top, width: s.w }}>
              <span
                className={`relative flex size-10 items-center justify-center rounded-full text-sm font-semibold shadow-[0_0_0_3px_#FBF8F3] ${side === 0 ? "bg-accent text-white" : "bg-soft text-ink"}`}
              >
                {p.name[0]?.toUpperCase()}
                {p.id === dealer.id && (
                  <span className={`absolute top-2 ${i === 1 ? "right-[calc(100%+6px)]" : "left-[calc(100%+6px)]"} rounded-full bg-ink px-2 py-1 text-[11px] font-bold whitespace-nowrap text-white`}>
                    Dealer
                  </span>
                )}
              </span>
              <span className="max-w-full truncate text-[13px] font-semibold">{p.name}</span>
            </div>
          );
        })}
      </div>

      <ol className="mx-6 flex flex-col rounded-xl border border-line bg-white px-4 py-1.5">
        {steps.map((step, i) => (
          <li key={i} className="flex items-center gap-3.5 border-line-soft py-3 not-last:border-b">
            <span className="w-4 font-serif text-[17px] font-bold text-accent">{i + 1}</span>
            <span className="text-sm leading-[1.4]">{step}</span>
          </li>
        ))}
      </ol>

      <label className="mx-6 mt-3 flex min-h-[60px] cursor-pointer items-center gap-3.5 rounded-xl border border-line bg-white px-4 py-3">
        <span className="flex flex-1 flex-col gap-0.5">
          <span className="text-[15px] font-semibold">Super samba round</span>
          <span className="text-xs leading-[1.4] text-subtle">
            Decide before you play. A super samba scores 3,000; without one, sambas earn no bonus this round.
          </span>
        </span>
        <input type="checkbox" className="peer sr-only" checked={superSamba} onChange={(e) => toggleSuperSamba(e.target.checked)} />
        <span
          aria-hidden="true"
          className={cx(
            "relative h-7 w-12 shrink-0 rounded-full transition-colors peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-ink",
            superSamba ? "bg-accent" : "bg-line",
          )}
        >
          <span className={cx("absolute top-0.5 size-6 rounded-full bg-white shadow transition-[left]", superSamba ? "left-[22px]" : "left-0.5")} />
        </span>
      </label>

      <div className="mt-auto px-6 pt-6 pb-[calc(32px+env(safe-area-inset-bottom))]">
        <Button className="h-[54px]" onClick={scoreRound}>
          Someone went out
        </Button>
      </div>
    </Screen>
  );
}
