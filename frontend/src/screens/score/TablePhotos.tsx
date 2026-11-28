import { useRef, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { useAddBoardPhotos, useCorrectPiles, useScanFeedback, useStartBoardScan } from "../../api/hooks";
import { FeedbackBox } from "../../components/FeedbackBox";
import type { BoardScan, BoardTeam, PhotoRequest, PileKind, ScoringSummary, TeamKey } from "../../api/types";
import { cardLabel } from "../../lib/cards";
import { Alert, Camera, Plus } from "../../components/icons";
import { PhotoInput } from "../../components/PhotoInput";
import { Avatar, Button, cx, Em, Footer, Intro, Note, Screen, Sheet, Spinner, StepBar } from "../../components/ui";
import { toShotError, useGameCtx, type ScanState } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";

export default function TablePhotos() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const start = useStartBoardScan();
  const add = useAddBoardPhotos();
  const correct = useCorrectPiles(draft.board?.scanId);
  const feedback = useScanFeedback("board", draft.board?.scanId);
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

  const onPick = (files: File[]) => {
    const urls = files.map((f) => URL.createObjectURL(f));
    const previewUrl = urls.at(-1)!;
    const adding = mode.current === "add" && board?.scanId && result?.can_add_photo;
    const takenFrom = side;
    const previews = adding ? [...board.previews, ...urls] : urls;
    const settle = (s: Partial<ScanState<BoardScan>>) =>
      update((d) => (d.board?.previews.at(-1) === previewUrl ? { ...d, board: { ...d.board, ...s } } : d));
    update((d) => ({
      ...d,
      board: adding
        ? { ...d.board!, previews, status: "reading", error: undefined, takenFrom }
        : { previews, status: "reading", takenFrom },
    }));
    const read = adding
      ? add.mutateAsync({ scanId: board.scanId!, images: files, takenFromTeam: takenFrom })
      : start.mutateAsync({ images: files, takenFromTeam: takenFrom, teamNames: names });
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
            <span className="text-[15px] font-semibold">Take photos of the table</span>
            <span className="px-6 text-center text-xs leading-[1.4] text-subtle">
              Stand at {teamName(side)}'s side. You can pick several at once: the whole table plus close-ups of
              each team's scoring area.
            </span>
          </button>
        )}

        {board && (
          <>
            <div className="flex gap-2 overflow-x-auto pb-1" aria-label="Photos of the table">
              {board.previews.map((url, i) => (
                <img key={url} src={url} alt={`Table photo ${i + 1}`} className="size-[64px] shrink-0 rounded-[10px] bg-ink object-cover" />
              ))}
              {!board.previews.length && result && (
                <span className="flex h-[64px] items-center text-[13px] text-subtle">
                  {result.photo_count} {result.photo_count === 1 ? "photo" : "photos"} of the table saved
                </span>
              )}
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
                    <TeamSummary
                      key={t.key}
                      team={t}
                      summary={result.scoring[i]!}
                      side={i as 0 | 1}
                      fixing={correct.isPending}
                      onFix={(ref, kind) =>
                        correct.mutate(
                          { [ref]: kind },
                          { onSuccess: (r) => update((d) => (d.board ? { ...d, board: { ...d.board, result: r } } : d)) },
                        )
                      }
                    />
                  ))}
                  {result.unassigned.length > 0 && (
                    <li className="rounded-xl border border-line px-3.5 py-3 text-[13px] text-subtle">
                      {result.unassigned.length} group{result.unassigned.length > 1 ? "s" : ""} of cards we couldn't place;
                      we'll ask whose they are.
                    </li>
                  )}
                </ul>

                {correct.isError && (
                  <p role="alert" className="text-sm text-heart">
                    Couldn't save that fix. {correct.error.message}
                  </p>
                )}
                {result.layout_issues.map((issue) => (
                  <Note key={issue} icon={<Alert />}>
                    <span className="font-semibold">Check this scoring pile.</span> {issue}
                  </Note>
                ))}
                {result.photo_requests.length > 1 && result.can_add_photo && !reading && (
                  <p className="text-[13px] leading-[1.4] text-subtle">
                    Take all of these, then pick them together in one go; we'll read them all at once.
                  </p>
                )}
                {result.photo_requests.map((r, i) => (
                  <RequestCard
                    key={i}
                    request={r}
                    canAdd={result.can_add_photo && !reading}
                    onTake={() => pick("add", r.shoot_from_team)}
                  />
                ))}
                <FeedbackBox
                  prompt="Something wrong? Tell us"
                  placeholder="e.g. The melds on the left are canastas of queens and sixes, not sambas."
                  busy={feedback.isPending}
                  error={feedback.error?.message}
                  waitHint="This takes about half a minute."
                  onSend={(note) =>
                    feedback.mutateAsync(note).then((r) =>
                      update((d) => (d.board ? { ...d, board: { ...d.board, result: r, status: "done", error: undefined } } : d)),
                    )
                  }
                />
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

const KINDS: { kind: PileKind; label: string; plural: string }[] = [
  { kind: "sevens", label: "7s canasta", plural: "7s" },
  { kind: "wild", label: "Wild canasta", plural: "wild" },
  { kind: "samba", label: "Samba", plural: "sambas" },
  { kind: "clean", label: "Clean canasta", plural: "clean" },
  { kind: "dirty", label: "Dirty canasta", plural: "dirty" },
];

/** A team's open melds and closed piles by kind, with a way to fix a misread pile. */
function TeamSummary({ team, summary, side, onFix, fixing }: {
  team: BoardTeam;
  summary: ScoringSummary;
  side: 0 | 1;
  onFix: (ref: string, kind: PileKind) => void;
  fixing: boolean;
}) {
  const [open, setOpen] = useState(false);
  const melds = team.open_melds.length;
  const { counts } = summary;
  const piles = [
    ...KINDS.map((k) => `${counts[k.kind]} ${k.plural}`),
    ...(counts.unknown ? [`${counts.unknown} unidentified`] : []),
    ...(summary.red_three_pile ? ["red 3s"] : []),
  ];
  return (
    <li className="flex flex-col gap-2.5 rounded-xl border border-line px-3.5 py-3">
      <div className="flex items-center gap-3">
        <Avatar name={team.name} side={side} size={32} />
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="truncate text-[15px] font-semibold">{team.name}</span>
          <span className="text-xs text-subtle">
            {melds} open meld{melds === 1 ? "" : "s"}
          </span>
        </span>
        {summary.piles.length > 0 && (
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((o) => !o)}
            className="h-10 shrink-0 px-2 text-[13px] font-semibold text-accent-deep hover:text-ink"
          >
            {open ? "Done" : "Fix piles"}
          </button>
        )}
      </div>
      <p className="text-[13px] leading-[1.45] tabular-nums">
        <span className="font-semibold">Closed: </span>
        {summary.piles.length ? piles.join(" · ") : "no scoring piles found"}
      </p>
      {open && (
        <ul className="flex flex-col gap-1.5 border-t border-line-soft pt-2.5">
          {summary.piles.map((p) => (
            <li key={p.ref} className="flex items-center gap-2.5">
              <span className="w-14 shrink-0 text-sm font-semibold tabular-nums">
                {p.top_card ? cardLabel(p.top_card) : "?"}
              </span>
              <span className="flex-1 text-xs text-subtle">
                {[p.cut_off && "cut off", p.corrected && "corrected"].filter(Boolean).join(" · ") || "top card"}
              </span>
              <select
                aria-label={`Kind of pile with ${p.top_card ? cardLabel(p.top_card) : "unknown card"} on top`}
                disabled={fixing}
                value={p.category && p.category !== "unknown" ? p.category : ""}
                onChange={(e) => onFix(p.ref, e.target.value as PileKind)}
                className="h-10 w-[150px] shrink-0 rounded-[10px] border border-line bg-white px-2.5 text-sm font-semibold"
              >
                {!p.category || p.category === "unknown" ? <option value="">Pick a kind</option> : null}
                {KINDS.map((k) => (
                  <option key={k.kind} value={k.kind}>
                    {k.label}
                  </option>
                ))}
              </select>
            </li>
          ))}
        </ul>
      )}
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
