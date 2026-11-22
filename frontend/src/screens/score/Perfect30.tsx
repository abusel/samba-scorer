import { useNavigate } from "react-router";
import { Avatar, Button, cx, Em, Footer, Intro, Note, Screen, Sheet, StepBar } from "../../components/ui";
import { Check } from "../../components/icons";
import { listNames, roster } from "../../lib/game";
import { useGameCtx } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";

export default function Perfect30() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const picked = new Set(draft.perfect30);
  const players = roster(game);
  const chosen = players.filter((r) => picked.has(r.player.id)).map((r) => r.player.name);

  const toggle = (id: string) =>
    update((d) => ({
      ...d,
      perfect30: d.perfect30.includes(id) ? d.perfect30.filter((x) => x !== id) : [...d.perfect30, id],
    }));

  return (
    <Screen>
      <GameTopBar back={`/games/${game.id}/deal`} right="1 of 5" />
      <StepBar total={5} current={1} />
      <Intro eyebrow="The pickup" title={<>Did anyone get a <Em>perfect 30</Em>?</>} className="pb-[26px]">
        Select everyone who picked up exactly 30 cards. More than one person can.
      </Intro>

      <Sheet>
        <div role="group" aria-label="Players with a perfect 30" className="grid grid-cols-2 gap-3">
          {players.map(({ player, team, teamIndex }) => {
            const on = picked.has(player.id);
            return (
              <button
                key={player.id}
                type="button"
                aria-pressed={on}
                onClick={() => toggle(player.id)}
                className={cx(
                  "relative flex min-h-32 flex-col items-start gap-3.5 rounded-xl bg-white text-left",
                  on ? "border-2 border-navy p-[15px]" : "border border-line p-4",
                )}
              >
                <Avatar name={player.name} side={teamIndex} size={44} />
                <span className="flex min-w-0 max-w-full flex-col items-start gap-1">
                  <span className="max-w-full truncate text-base font-semibold text-navy">{player.name}</span>
                  <span className="text-xs text-muted">Team {team.name}</span>
                </span>
                <span
                  aria-hidden="true"
                  className={cx(
                    "absolute top-3 right-3 flex size-[22px] items-center justify-center rounded-md",
                    on ? "bg-navy text-snow" : "border-[1.5px] border-faint bg-white",
                  )}
                >
                  {on && <Check size={14} />}
                </span>
              </button>
            );
          })}
        </div>

        <Button variant="light" onClick={() => update((d) => ({ ...d, perfect30: [] }))}>
          Nobody did
        </Button>

        <Note>
          {chosen.length === 0
            ? "Nobody selected. No pickup bonus this hand."
            : `${listNames(chosen)} ${chosen.length === 1 ? "gets" : "each get"} the perfect-30 bonus.`}
        </Note>

        <Footer>
          <Button onClick={() => navigate(`/games/${game.id}/score/went-out`)}>Continue</Button>
        </Footer>
      </Sheet>
    </Screen>
  );
}
