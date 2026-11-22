import { useNavigate } from "react-router";
import { Button, Em, Intro, Screen } from "../../components/ui";
import { currentHandNumber, dealerFor, listNames, seating, teamOf } from "../../lib/game";
import { useGameCtx } from "./context";
import { GameTopBar } from "./GameTopBar";

// Seat positions around the table, clockwise from the top (390px-wide stage).
const SEATS = [
  { left: 155, top: 0, w: 80 },
  { left: 302, top: 132, w: 72 },
  { left: 155, top: 254, w: 80 },
  { left: 16, top: 132, w: 72 },
];

const STEPS = [
  "Shuffle three decks and six jokers together.",
  "Deal 15 cards to each player.",
  "Turn one card up to start the discard pile.",
];

export default function Deal() {
  const { game, draft, resetDraft } = useGameCtx();
  const navigate = useNavigate();
  const n = currentHandNumber(game);
  const dealer = dealerFor(game, n);
  const seats = seating(game);
  const pairs = game.teams.map((t) => listNames(t.players.map((p) => p.name)).replace(" and ", " across from "));

  const scoreHand = () => {
    // A draft left over from a hand that's already been tallied doesn't carry over.
    if (draft.submittedHand !== null) resetDraft();
    navigate(`/games/${game.id}/score/perfect-30`);
  };

  return (
    <Screen>
      <GameTopBar back="/" />
      <Intro title={<>Shuffle up and <Em>deal</Em>.</>} className="pt-5 pb-0">
        {dealer.name} deals this hand. Come back when someone goes out.
      </Intro>

      <div
        role="img"
        aria-label={`Seating: ${pairs.join(", ")}. ${dealer.name} is dealing.`}
        className="relative mx-auto h-[318px] w-[390px] max-w-full shrink-0"
      >
        <div className="absolute top-11 left-20 size-[230px] rounded-full border border-sky/28 bg-ruth/16" />
        <div className="absolute top-[68px] left-[104px] size-[182px] rounded-full border border-dashed border-sky/22" />
        {[0, 1, 2].map((i) => (
          <div
            key={i}
            className="absolute flex h-[72px] w-[50px] items-center justify-center rounded-md bg-ruth font-serif text-xl text-mist italic"
            style={{
              left: 134 + i * 3,
              top: 122 - i * 3,
              boxShadow: `inset 0 0 0 4px #1F46AF, inset 0 0 0 5px rgba(250,250,250,0.5)${i === 2 ? ", 0 12px 24px -10px rgba(0,0,0,0.8)" : ""}`,
            }}
          >
            {i === 2 ? "S" : null}
          </div>
        ))}
        <div className="absolute top-[116px] left-[200px] h-[72px] w-[50px] rotate-6 rounded-md bg-white font-serif text-navy shadow-[0_12px_24px_-10px_rgba(0,0,0,0.8)]">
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
                className={`relative flex size-10 items-center justify-center rounded-full text-sm font-semibold shadow-[0_0_0_3px_#060D20] ${side === 0 ? "bg-ruth text-snow" : "bg-mist text-navy"}`}
              >
                {p.name[0]?.toUpperCase()}
                {p.id === dealer.id && (
                  <span className={`absolute top-2 ${i === 1 ? "right-[calc(100%+6px)]" : "left-[calc(100%+6px)]"} rounded-full bg-sky px-2 py-1 text-[11px] font-bold whitespace-nowrap text-navy`}>
                    Dealer
                  </span>
                )}
              </span>
              <span className="max-w-full truncate text-[13px] font-semibold">{p.name}</span>
            </div>
          );
        })}
      </div>

      <ol className="mx-6 flex flex-col rounded-xl border border-mist/12 bg-mist/6 px-4 py-1.5">
        {STEPS.map((step, i) => (
          <li key={i} className="flex items-center gap-3.5 border-mist/10 py-3 not-last:border-b">
            <span className="w-4 font-serif text-[17px] font-bold text-sky">{i + 1}</span>
            <span className="text-sm leading-[1.4]">{step}</span>
          </li>
        ))}
      </ol>

      <div className="mt-auto px-6 pt-6 pb-[calc(32px+env(safe-area-inset-bottom))]">
        <Button className="h-[54px]" onClick={scoreHand}>
          Someone went out
        </Button>
      </div>
    </Screen>
  );
}
