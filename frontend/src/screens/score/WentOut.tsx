import { useNavigate } from "react-router";
import { Avatar, Button, cx, Em, Footer, Intro, Note, Screen, Sheet, StepBar } from "../../components/ui";
import { Camera } from "../../components/icons";
import { roster } from "../../lib/game";
import { useGameCtx } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";
import { holders } from "./holders";

export default function WentOut() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const order = draft.wentOut ? holders(game, draft.wentOut) : null;

  return (
    <Screen>
      <GameTopBar back={`/games/${game.id}/score/perfect-30`} right="2 of 5" />
      <StepBar total={5} current={2} />
      <Intro eyebrow="The finish" title={<>Who <Em>went out</Em>?</>} className="pb-[26px]">
        Their team gets the going-out bonus. Everyone else still has cards to count.
      </Intro>

      <Sheet className="gap-2.5">
        <div role="radiogroup" aria-label="Player who went out" className="flex flex-col gap-2.5">
          {roster(game).map(({ player, team, teamIndex }) => {
            const on = draft.wentOut === player.id;
            return (
              <button
                key={player.id}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => update((d) => ({ ...d, wentOut: player.id }))}
                className={cx(
                  "flex h-[72px] w-full items-center gap-3.5 rounded-xl bg-white text-left",
                  on ? "border-2 border-navy px-[15px]" : "border border-line px-4",
                )}
              >
                <Avatar name={player.name} side={teamIndex} />
                <span className="flex min-w-0 flex-1 flex-col items-start gap-1">
                  <span className="max-w-full truncate text-base font-semibold text-navy">{player.name}</span>
                  <span className="text-xs text-muted">Team {team.name}</span>
                </span>
                {on ? (
                  <span aria-hidden="true" className="flex size-[22px] items-center justify-center rounded-full bg-navy">
                    <span className="size-2 rounded-full bg-snow" />
                  </span>
                ) : (
                  <span aria-hidden="true" className="size-[22px] rounded-full border-[1.5px] border-faint" />
                )}
              </button>
            );
          })}
        </div>

        <div className="mt-1.5">
          <Note icon={<Camera />}>
            {order
              ? `Next, photograph the three hands still holding cards: ${order[0]!.name} first, then ${order[1]!.name} and ${order[2]!.name}.`
              : "Pick who went out. Next you'll photograph the three hands still holding cards."}
          </Note>
        </div>

        <Footer>
          <Button disabled={!draft.wentOut} onClick={() => navigate(`/games/${game.id}/score/hands`)}>
            Continue
          </Button>
        </Footer>
      </Sheet>
    </Screen>
  );
}
