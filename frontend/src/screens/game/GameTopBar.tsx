import type { ReactNode } from "react";
import { BackButton, TopBar } from "../../components/ui";
import { fmt } from "../../lib/game";
import { useGameCtx } from "./context";

export function GameTopBar({ back, right, round }: { back: string; right?: ReactNode; round?: number }) {
  const { game, draft } = useGameCtx();
  // While re-editing a saved round, keep showing that round's number.
  const n = round ?? draft.savedRound ?? game.next_round;
  const [a, b] = game.teams;
  return (
    <TopBar
      back={<BackButton to={back} />}
      title={`Round ${n}`}
      subtitle={`${a.name} ${fmt(a.score)} · ${b.name} ${fmt(b.score)}`}
      right={right}
    />
  );
}
