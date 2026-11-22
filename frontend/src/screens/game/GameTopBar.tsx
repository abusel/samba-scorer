import type { ReactNode } from "react";
import { BackButton, TopBar } from "../../components/ui";
import { currentHandNumber, fmt, teamScore } from "../../lib/game";
import { useGameCtx } from "./context";

export function GameTopBar({ back, right, hand }: { back: string; right?: ReactNode; hand?: number }) {
  const { game, draft } = useGameCtx();
  // While re-editing a tallied hand, keep showing that hand's number.
  const n = hand ?? draft.submittedHand ?? currentHandNumber(game);
  return (
    <TopBar
      back={<BackButton to={back} />}
      title={`Hand ${n}`}
      subtitle={`${game.teams[0].name} ${fmt(teamScore(game, 0))} · ${game.teams[1].name} ${fmt(teamScore(game, 1))}`}
      right={right}
    />
  );
}
