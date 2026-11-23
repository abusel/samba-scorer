import { Navigate, useNavigate, useSearchParams } from "react-router";
import { useCreateGame } from "../../api/hooks";
import { Avatar, BackButton, Button, cx, Em, Field, Footer, Intro, Screen, Sheet, Spinner, StepBar, TopBar } from "../../components/ui";
import { TeamCard } from "./TeamCard";
import { formatScoreInput, parseScore, playerLabel, teamLabel, useNewGameDraft } from "./draft";

const MAX_ROUNDS = 20; // matches the backend's limit

export default function Team2() {
  const { teams, setTeam, dealer, setDealer, end, setEnd } = useNewGameDraft();
  const [t1, t] = teams;
  const navigate = useNavigate();
  const resume = useSearchParams()[0].has("resume") ? "?resume=1" : "";
  const create = useCreateGame();

  // Deep-linked or refreshed past step 1: start over.
  if (!t1.p1.trim() || !t1.p2.trim()) return <Navigate to={`/new/team-1${resume}`} replace />;

  const target = parseScore(end.target);
  const ready = t.p1.trim() && t.p2.trim() && (end.type === "rounds" || target > 0);
  // In seating order (partners across), which is what the backend's dealer index means.
  const dealers = [
    { name: t1.p1, side: 0 as const },
    { name: playerLabel(t.p1, 1), side: 1 as const },
    { name: t1.p2, side: 0 as const },
    { name: playerLabel(t.p2, 2), side: 1 as const },
  ];

  const start = () =>
    create.mutate(
      {
        teams: [
          { name: teamLabel(t1, 0), starting_score: parseScore(t1.score), player_names: [t1.p1.trim(), t1.p2.trim()] },
          { name: teamLabel(t, 1), starting_score: parseScore(t.score), player_names: [t.p1.trim(), t.p2.trim()] },
        ],
        first_dealer_index: dealer,
        end: end.type === "rounds" ? { type: "rounds", rounds: end.rounds } : { type: "target", target },
      },
      { onSuccess: (game) => navigate(`/games/${game.id}/deal`, { replace: true }) },
    );

  return (
    <Screen>
      <TopBar back={<BackButton to={`/new/team-1${resume}`} />} title={resume ? "Resume game" : "New game"} right="2 of 2" />
      <StepBar total={2} current={2} />
      <Intro eyebrow="Team 2" title={<>And <Em>the other side</Em>.</>} className="pb-5">
        Playing against {teamLabel(t1, 0)}: {t1.p1.trim()} &amp; {t1.p2.trim()}.
      </Intro>

      <TeamCard side={1} name={teamLabel(t, 1)} pair={`${playerLabel(t.p1, 1)} & ${playerLabel(t.p2, 2)}`} score={t.score} />

      <Sheet>
        <form
          className="contents"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !create.isPending) start();
          }}
        >
          <div className="flex gap-2.5">
            <Field id="team2" label="Team name" className="flex-1" value={t.name} placeholder="Team 2" onChange={(e) => setTeam(1, { name: e.target.value })} />
            <Field
              id="score2"
              label="Score so far"
              className="w-[116px] shrink-0 [&_input]:text-right [&_input]:tabular-nums"
              inputMode="numeric"
              value={t.score}
              onChange={(e) => setTeam(1, { score: formatScoreInput(e.target.value) })}
            />
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            <Field id="p3" label="Player 1" autoComplete="off" value={t.p1} onChange={(e) => setTeam(1, { p1: e.target.value })} />
            <Field id="p4" label="Player 2" autoComplete="off" value={t.p2} onChange={(e) => setTeam(1, { p2: e.target.value })} />
          </div>

          <div className="flex flex-col gap-2 pt-1.5">
            <span id="dealer-label" className="text-[13px] font-semibold">
              Who deals first?
            </span>
            <div role="group" aria-labelledby="dealer-label" className="grid grid-cols-2 gap-2">
              {dealers.map((d, i) => {
                const on = dealer === i;
                return (
                  <button
                    key={i}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setDealer(i)}
                    className={cx(
                      "flex h-12 items-center gap-2.5 rounded-[10px] bg-white text-left text-[15px] font-semibold text-ink",
                      on ? "border-2 border-ink px-[11px]" : "border border-line px-3",
                    )}
                  >
                    <Avatar name={d.name} side={d.side} size={26} />
                    <span className="truncate">{d.name}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-col gap-2 pt-1.5">
            <span id="end-label" className="text-[13px] font-semibold">
              How does the game end?
            </span>
            <div role="radiogroup" aria-labelledby="end-label" className="grid grid-cols-2 gap-1.5 rounded-[10px] bg-quiet p-1">
              {(["rounds", "target"] as const).map((type) => (
                <button
                  key={type}
                  type="button"
                  role="radio"
                  aria-checked={end.type === type}
                  onClick={() => setEnd({ type })}
                  className={cx(
                    "h-11 rounded-lg border text-sm font-semibold",
                    end.type === type ? "border-ink bg-ink text-white" : "border-transparent text-ink hover:bg-white",
                  )}
                >
                  {type === "rounds" ? "After set rounds" : "First to a score"}
                </button>
              ))}
            </div>
            {end.type === "rounds" ? (
              <div role="group" aria-label="Number of rounds" className="flex items-center justify-between rounded-[10px] bg-quiet p-2">
                <button
                  type="button"
                  aria-label="One fewer round"
                  disabled={end.rounds <= 1}
                  onClick={() => setEnd({ rounds: end.rounds - 1 })}
                  className="flex size-12 items-center justify-center rounded-[10px] border border-line bg-white text-xl text-ink disabled:opacity-40"
                >
                  −
                </button>
                <span aria-live="polite" className="flex flex-col items-center gap-0.5">
                  <span className="font-serif text-[28px] leading-none font-bold tabular-nums">{end.rounds}</span>
                  <span className="text-xs text-subtle">{end.rounds === 1 ? "round" : "rounds"}</span>
                </span>
                <button
                  type="button"
                  aria-label="One more round"
                  disabled={end.rounds >= MAX_ROUNDS}
                  onClick={() => setEnd({ rounds: end.rounds + 1 })}
                  className="flex size-12 items-center justify-center rounded-[10px] border border-line bg-white text-xl text-ink disabled:opacity-40"
                >
                  +
                </button>
              </div>
            ) : (
              <Field
                id="target"
                label="Winning score"
                className="[&_input]:tabular-nums"
                inputMode="numeric"
                value={end.target}
                onChange={(e) => setEnd({ target: formatScoreInput(e.target.value) })}
              />
            )}
          </div>

          {create.isError && (
            <p role="alert" className="text-sm text-heart">
              Couldn't start the game. {create.error.message}
            </p>
          )}

          <Footer>
            <Button type="submit" disabled={!ready || create.isPending}>
              {create.isPending ? <Spinner /> : "Start the game"}
            </Button>
          </Footer>
        </form>
      </Sheet>
    </Screen>
  );
}
