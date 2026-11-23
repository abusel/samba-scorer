import { useRef, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { useAddBoardPhoto, useStartBoardScan } from "../../api/hooks";
import type { BoardScan, BoardTeam, PhotoRequest, TeamKey } from "../../api/types";
import { Alert, Camera, Plus } from "../../components/icons";
import { PhotoInput } from "../../components/PhotoInput";
import { Avatar, Button, cx, Em, Footer, Intro, Note, Screen, Sheet, Spinner, StepBar } from "../../components/ui";
import { toShotError, useGameCtx, type ScanState } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";

export default function TablePhotos() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const start = useStartBoardScan();
  const add = useAddBoardPhoto();
  const input = useRef<HTMLInputElement>(null);
  const mode = useRef<"new" | "add">("new");
  const board = draft.board;
  const [side, setSide] = useState<TeamKey>(board?.takenFrom ?? "A");

  if (!draft.wentOut) return <Navigate to={`/games/${game.id}/score/went-out`} replace />;

  const result = board?.result;
  const reading = board?.status === "reading";
  const names: [string, string] = [game.teams[0].name, game.teams[1].name];
  const teamName = (k: TeamKey) => (k === "A" ? names[0] : names[1]);

  const pick = (m: "new" | "add", from?: TeamKey | null) => {
    mode.current = m;
    if (from) setSide(from);
    input.current?.click();
  };

  const onPick = (file: File) => {
    const previewUrl = URL.createObjectURL(file);
    const adding = mode.current === "add" && board?.scanId && result?.can_add_photo;
    const takenFrom = side;
    const previews = adding ? [...board.previews, previewUrl] : [previewUrl];
    const settle = (s: Partial<ScanState<BoardScan>>) =>
      update((d) => (d.board?.previews.at(-1) === previewUrl ? { ...d, board: { ...d.board, ...s } } : d));
    update((d) => ({
      ...d,
      board: adding
        ? { ...d.board!, previews, status: "reading", error: undefined, takenFrom }
        : { previews, status: "reading", takenFrom },
    }));
    const read = adding
      ? add.mutateAsync({ scanId: board.scanId!, image: file, takenFromTeam: takenFrom })
      : start.mutateAsync({ image: file, takenFromTeam: takenFrom, teamNames: names });
    read.then(
      (r) => settle({ scanId: r.scan_id, status: "done", result: r, error: undefined }),
      // A failed extra photo is discarded server-side; keep the previous reading.
      (e: unknown) => settle(adding ? { status: "done", error: toShotError(e), previews: board.previews } : { status: "error", error: toShotError(e) }),
    );
  };

  return (
    <Screen>
      <GameTopBar back={`/games/${game.id}/score/hands`} right="4 of 5" />
      <StepBar total={5} current={4} />
      <Intro eyebrow="Racks done" title={<>Now <Em>the table</Em>.</>}>
        Photograph every team's melds and scoring piles. If something's cut off, we'll say where to take the next shot.
      </Intro>

      <Sheet className="pt-[22px]">
        <div className="flex flex-col gap-2">
          <span id="side-label" className="text-[13px] font-semibold">
            Whose side of the table are you shooting from?
          </span>
          <div role="radiogroup" aria-labelledby="side-label" className="grid grid-cols-2 gap-1.5 rounded-[10px] bg-quiet p-1">
            {(["A", "B"] as const).map((k, i) => (
              <button
                key={k}
                type="button"
                role="radio"
                aria-checked={side === k}
                onClick={() => setSide(k)}
                className={cx(
                  "flex h-11 items-center justify-center gap-2 rounded-lg border px-2 text-sm font-semibold",
                  side === k ? "border-ink bg-ink text-white" : "border-transparent text-ink hover:bg-white",
                )}
              >
                <Avatar name={names[i]!} side={i as 0 | 1} size={22} />
                <span className="truncate">{names[i]}</span>
              </button>
            ))}
          </div>
        </div>

        {!board && (
          <button
            type="button"
            onClick={() => pick("new")}
            className="flex min-h-[132px] flex-col items-center justify-center gap-2.5 rounded-xl border-[1.5px] border-dashed border-faint text-accent-deep hover:bg-quiet"
          >
            <Camera size={26} />
            <span className="text-[15px] font-semibold">Take a photo of the table</span>
            <span className="text-xs text-subtle">Stand at {teamName(side)}'s side and get every meld in frame.</span>
          </button>
        )}

        {board && (
          <>
            <div className="flex gap-2 overflow-x-auto pb-1" aria-label="Photos of the table">
              {board.previews.map((url, i) => (
                <img key={url} src={url} alt={`Table photo ${i + 1}`} className="size-[64px] shrink-0 rounded-[10px] bg-ink object-cover" />
              ))}
              {reading && (
                <span className="flex size-[64px] shrink-0 items-center justify-center rounded-[10px] bg-quiet">
                  <Spinner className="size-5 text-subtle" />
                </span>
              )}
            </div>

            {reading && (
              <p className="flex items-center gap-2.5 text-sm text-subtle" role="status">
                Reading the table… this can take half a minute.
              </p>
            )}

            {board.error && (
              <div role="alert" className="flex items-start gap-2.5 rounded-xl border border-line p-3.5 text-sm">
                <Alert className="mt-px shrink-0 text-heart" />
                <span className="flex-1">{board.error.message}</span>
              </div>
            )}

            {result && (
              <>
                <ul className="flex flex-col gap-2">
                  {result.teams.map((t, i) => (
                    <TeamSummary key={t.key} team={t} side={i as 0 | 1} />
                  ))}
                  {result.unassigned.length > 0 && (
                    <li className="rounded-xl border border-line px-3.5 py-3 text-[13px] text-subtle">
                      {result.unassigned.length} group{result.unassigned.length > 1 ? "s" : ""} of cards we couldn't place;
                      we'll ask whose they are.
                    </li>
                  )}
                </ul>

                {result.layout_issues.map((issue) => (
                  <Note key={issue} icon={<Alert />}>
                    <span className="font-semibold">Check this scoring pile.</span> {issue}
                  </Note>
                ))}
                {result.photo_requests.map((r, i) => (
                  <RequestCard
                    key={i}
                    request={r}
                    canAdd={result.can_add_photo && !reading}
                    onTake={() => pick("add", r.shoot_from_team)}
                  />
                ))}
                {result.status === "incomplete" && (
                  <Note>That's the most photos one table can take. We'll ask about anything still out of view.</Note>
                )}
                {result.status === "complete" && result.can_add_photo && (
                  <button
                    type="button"
                    disabled={reading}
                    onClick={() => pick("add")}
                    className="flex h-11 items-center justify-center gap-1.5 text-[13px] font-semibold text-accent-deep hover:text-ink disabled:opacity-40"
                  >
                    <Plus size={16} /> Add another photo
                  </button>
                )}
              </>
            )}
          </>
        )}
        <PhotoInput ref={input} label="Photo of the table" onPick={onPick} />

        <Footer>
          {board && !reading && (
            <Button variant="light" onClick={() => pick("new")}>
              Start the table over
            </Button>
          )}
          <Button disabled={!result || reading} onClick={() => navigate(`/games/${game.id}/score/questions`)}>
            {result?.status === "needs_more_photos" ? "Continue without more photos" : "Continue"}
          </Button>
        </Footer>
      </Sheet>
    </Screen>
  );
}

function TeamSummary({ team, side }: { team: BoardTeam; side: 0 | 1 }) {
  const melds = team.open_melds.length;
  const piles = team.scoring_piles.length;
  const parts = [
    `${melds} open meld${melds === 1 ? "" : "s"}`,
    `${piles} scoring pile${piles === 1 ? "" : "s"}`,
    ...(team.red_three_pile ? ["red 3s"] : []),
  ];
  return (
    <li className="flex items-center gap-3 rounded-xl border border-line px-3.5 py-3">
      <Avatar name={team.name} side={side} size={32} />
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="truncate text-[15px] font-semibold">{team.name}</span>
        <span className="text-xs text-subtle">{parts.join(" · ")}</span>
      </span>
    </li>
  );
}

function RequestCard({ request, canAdd, onTake }: { request: PhotoRequest; canAdd: boolean; onTake: () => void }) {
  return (
    <div className="flex flex-col gap-2.5 rounded-xl border-2 border-ink p-3.5">
      <span className="text-[13px] font-semibold text-accent-deep">We need another photo</span>
      <span className="text-sm leading-[1.4]">{request.message}</span>
      {canAdd && (
        <Button className="h-11 text-sm" onClick={onTake}>
          <Camera size={18} />
          {request.shoot_from_team_name ? `Take it from ${request.shoot_from_team_name}'s side` : "Take this photo"}
        </Button>
      )}
    </div>
  );
}
