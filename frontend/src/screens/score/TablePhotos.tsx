import { useRef, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { useAnalyzeTablePhoto } from "../../api/hooks";
import type { TablePhotoAnalysis } from "../../api/types";
import { Alert, Camera, Check } from "../../components/icons";
import { PhotoInput } from "../../components/PhotoInput";
import { Button, cx, Em, Footer, Intro, Screen, Sheet, Spinner, StepBar } from "../../components/ui";
import { possessive, roster } from "../../lib/game";
import { toShotError, useGameCtx, type Shot } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";

interface ShotSpec {
  key: string; // "board" or player id
  title: string;
  sub: string;
  kind: "board" | "scoring_pile";
}

export default function TablePhotos() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const analyze = useAnalyzeTablePhoto();
  const input = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState<ShotSpec | null>(null);

  if (!draft.wentOut) return <Navigate to={`/games/${game.id}/score/went-out`} replace />;

  const shots: ShotSpec[] = [
    { key: "board", title: "Main board", sub: "All melds on the table", kind: "board" },
    ...roster(game).map(({ player, team }) => ({
      key: player.id,
      title: `${possessive(player.name)} scoring pile`,
      sub: `Team ${team.name}`,
      kind: "scoring_pile" as const,
    })),
  ];
  const doneCount = shots.filter((s) => draft.table[s.key]?.status === "done").length;
  const upNext = shots.find((s) => !draft.table[s.key])?.key;

  const open = (spec: ShotSpec) => {
    setTarget(spec);
    input.current?.click();
  };

  const onPick = (file: File) => {
    if (!target) return;
    const { key, kind } = target;
    const base = { file, previewUrl: URL.createObjectURL(file) };
    const settle = (s: Shot<TablePhotoAnalysis>) =>
      update((d) => (d.table[key]?.file === file ? { ...d, table: { ...d.table, [key]: s } } : d));
    update((d) => ({ ...d, table: { ...d.table, [key]: { ...base, status: "reading" } } }));
    analyze.mutateAsync({ image: file, kind, playerId: kind === "board" ? null : key }).then(
      (result) => settle({ ...base, status: "done", result }),
      (e: unknown) => settle({ ...base, status: "error", error: toShotError(e) }),
    );
  };

  return (
    <Screen>
      <GameTopBar back={`/games/${game.id}/score/hands`} right="4 of 5" />
      <StepBar total={5} current={4} />
      <Intro eyebrow="Hands done" title={<>Now <Em>the table</Em>.</>}>
        One shot of the main board, then each player's scoring pile.
      </Intro>

      <Sheet className="pt-[22px]">
        <div className="flex flex-col gap-2">
          <div className="flex items-baseline justify-between">
            <span className="text-sm font-semibold">Shot list</span>
            <span className="text-[13px] text-subtle tabular-nums">
              {doneCount} of {shots.length} photos
            </span>
          </div>
          <div aria-hidden="true" className="h-1.5 overflow-hidden rounded-full bg-quiet">
            <div className="h-1.5 rounded-full bg-ink transition-[width]" style={{ width: `${(doneCount / shots.length) * 100}%` }} />
          </div>
        </div>

        <ul className="flex flex-col gap-2">
          {shots.map((spec) => (
            <ShotRow key={spec.key} spec={spec} shot={draft.table[spec.key]} next={spec.key === upNext} onTake={() => open(spec)} />
          ))}
        </ul>
        <PhotoInput ref={input} label={target ? `Photo of ${target.title}` : "Table photo"} onPick={onPick} />

        <Footer>
          <Button disabled={doneCount < shots.length} onClick={() => navigate(`/games/${game.id}/score/questions`)}>
            Continue
          </Button>
        </Footer>
      </Sheet>
    </Screen>
  );
}

function ShotRow({ spec, shot, next, onTake }: {
  spec: ShotSpec;
  shot?: Shot<TablePhotoAnalysis>;
  next: boolean;
  onTake: () => void;
}) {
  const status = shot?.status;
  const sub =
    status === "done"
      ? spec.kind === "board"
        ? shot!.result!.summary
        : `${spec.sub} · ${shot!.result!.summary}`
      : status === "reading"
        ? "Reading…"
        : status === "error"
          ? shot!.error!.message
          : next
            ? `${spec.sub} · up next`
            : spec.sub;

  return (
    <li
      className={cx(
        "flex min-h-[72px] items-center gap-3 rounded-xl py-2.5",
        next ? "border-2 border-ink px-[11px]" : "border border-line px-3",
      )}
    >
      {shot ? (
        <img src={shot.previewUrl} alt="" className="size-[52px] shrink-0 rounded-[10px] bg-ink object-cover" />
      ) : (
        <span
          aria-hidden="true"
          className={cx(
            "flex size-[52px] shrink-0 items-center justify-center rounded-[10px] border-[1.5px] border-dashed",
            next ? "border-faint text-ink" : "border-line text-subtle",
          )}
        >
          <Camera size={20} />
        </span>
      )}
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="truncate text-[15px] font-semibold">{spec.title}</span>
        <span className={cx("text-xs", status === "error" ? "text-heart" : "text-subtle")}>{sub}</span>
      </span>

      {status === "reading" && <Spinner className="size-[18px] text-subtle" />}
      {status === "done" && (
        <span aria-label="Captured" className="flex size-[22px] shrink-0 items-center justify-center rounded-full bg-ink text-white">
          <Check size={13} />
        </span>
      )}
      {status === "error" && <Alert className="shrink-0 text-heart" />}

      {shot && status !== "reading" ? (
        <button type="button" onClick={onTake} className="h-11 shrink-0 px-2.5 text-[13px] font-semibold text-accent-deep hover:text-ink">
          {status === "error" ? "Try again" : "Retake"}
        </button>
      ) : !shot ? (
        <button
          type="button"
          onClick={onTake}
          aria-label={`Take photo of ${spec.title}`}
          className={cx(
            "flex h-10 shrink-0 items-center rounded-[10px] px-3.5 text-[13px] font-semibold",
            next ? "bg-accent text-white hover:bg-accent-hover" : "text-accent-deep hover:bg-quiet",
          )}
        >
          Take photo
        </button>
      ) : null}
    </li>
  );
}
