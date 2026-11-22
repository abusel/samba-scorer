import { useNavigate, useSearchParams } from "react-router";
import { BackButton, Button, Em, Field, Footer, Intro, Screen, Sheet, StepBar, TopBar } from "../../components/ui";
import { TeamCard } from "./TeamCard";
import { formatScoreInput, playerLabel, teamLabel, useNewGameDraft } from "./draft";

export default function Team1() {
  const { teams, setTeam } = useNewGameDraft();
  const t = teams[0];
  const navigate = useNavigate();
  const resuming = useSearchParams()[0].has("resume");
  const ready = t.p1.trim() && t.p2.trim();

  return (
    <Screen>
      <TopBar back={<BackButton to="/" />} title={resuming ? "Resume game" : "New game"} right="1 of 2" />
      <StepBar total={2} current={1} />
      <Intro eyebrow="Team 1" title={<>Name your <Em>first team</Em>.</>} className="pb-5">
        Partners sit across from each other.
      </Intro>

      <TeamCard
        side={0}
        name={teamLabel(t, 0)}
        pair={`${playerLabel(t.p1, 1)} & ${playerLabel(t.p2, 2)}`}
        score={t.score}
      />

      <Sheet>
        <form
          className="contents"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready) navigate(`/new/team-2${resuming ? "?resume=1" : ""}`);
          }}
        >
          <div className="flex gap-2.5">
            <Field
              id="team1"
              label="Team name"
              className="flex-1"
              value={t.name}
              placeholder="Team 1"
              onChange={(e) => setTeam(0, { name: e.target.value })}
            />
            <Field
              id="score1"
              label="Score so far"
              className="w-[116px] shrink-0 [&_input]:text-right [&_input]:tabular-nums"
              inputMode="numeric"
              value={t.score}
              autoFocus={resuming}
              onChange={(e) => setTeam(0, { score: formatScoreInput(e.target.value) })}
            />
          </div>
          <Field id="p1" label="Player 1" autoComplete="off" value={t.p1} onChange={(e) => setTeam(0, { p1: e.target.value })} />
          <Field id="p2" label="Player 2" autoComplete="off" value={t.p2} onChange={(e) => setTeam(0, { p2: e.target.value })} />
          <p className="text-xs leading-[1.4] text-subtle">
            New game? Leave the score at 0. Picking up midway? Enter this team's total so far.
          </p>
          <Footer>
            <Button type="submit" disabled={!ready}>
              Next team
            </Button>
          </Footer>
        </form>
      </Sheet>
    </Screen>
  );
}
