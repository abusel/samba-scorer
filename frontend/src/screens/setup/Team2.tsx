import { Navigate, useNavigate, useSearchParams } from "react-router";
import { useCreateGame } from "../../api/hooks";
import { Avatar, BackButton, Button, cx, Em, Field, Footer, Intro, Screen, Sheet, Spinner, StepBar, TopBar } from "../../components/ui";
import { TeamCard } from "./TeamCard";
import { formatScoreInput, parseScore, playerLabel, teamLabel, useNewGameDraft } from "./draft";

export default function Team2() {
  const { teams, setTeam, dealer, setDealer } = useNewGameDraft();
  const [t1, t] = teams;
  const navigate = useNavigate();
  const resume = useSearchParams()[0].has("resume") ? "?resume=1" : "";
  const create = useCreateGame();

  // Deep-linked or refreshed past step 1: start over.
  if (!t1.p1.trim() || !t1.p2.trim()) return <Navigate to={`/new/team-1${resume}`} replace />;

  const ready = t.p1.trim() && t.p2.trim();
  const dealers = [
    { name: t1.p1, side: 0 as const },
    { name: t1.p2, side: 0 as const },
    { name: playerLabel(t.p1, 1), side: 1 as const },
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
                      "flex h-12 items-center gap-2.5 rounded-[10px] bg-white text-left text-[15px] font-semibold text-navy",
                      on ? "border-2 border-navy px-[11px]" : "border border-line px-3",
                    )}
                  >
                    <Avatar name={d.name} side={d.side} size={26} />
                    <span className="truncate">{d.name}</span>
                  </button>
                );
              })}
            </div>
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
