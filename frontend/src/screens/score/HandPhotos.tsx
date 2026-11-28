import { useRef, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { useAddHandPhotos, useScanFeedback, useStartHandScan } from "../../api/hooks";
import { FeedbackBox } from "../../components/FeedbackBox";
import type { HandScan, Player } from "../../api/types";
import { ArrowRight, Camera, Check, Plus, Retry } from "../../components/icons";
import { PhotoInput } from "../../components/PhotoInput";
import { PlayingCard } from "../../components/PlayingCard";
import { cx, Em, Screen, Spinner, StepBar } from "../../components/ui";
import { rackValue } from "../../lib/cards";
import { partnerOf, playerName, possessive, teamOf } from "../../lib/game";
import { toShotError, useGameCtx, type ScanState } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";
import { holders } from "./holders";

export default function HandPhotos() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const start = useStartHandScan();
  const add = useAddHandPhotos();
  const input = useRef<HTMLInputElement>(null);
  // What the next picked photo is for: a fresh scan (first photo / retake) or an extra photo.
  const mode = useRef<"new" | "add">("new");

  const order = draft.wentOut ? holders(game, draft.wentOut) : [];
  const firstOpen = order.find((p) => draft.hands[p.id]?.status !== "done") ?? order[0];
  const [activeId, setActiveId] = useState(firstOpen?.id);

  if (!draft.wentOut) return <Navigate to={`/games/${game.id}/score/went-out`} replace />;

  const active = order.find((p) => p.id === activeId) ?? order[0]!;
  const shot = draft.hands[active.id];
  const idx = order.indexOf(active);
  const allDone = order.every((p) => draft.hands[p.id]?.status === "done");
  const nextOpen = order.find((p, i) => i > idx && draft.hands[p.id]?.status !== "done") ?? order.find((p) => draft.hands[p.id]?.status !== "done");

  const pick = (m: "new" | "add") => {
    mode.current = m;
    input.current?.click();
  };

  const onPick = (files: File[]) => {
    const id = active.id;
    const urls = files.map((f) => URL.createObjectURL(f));
    const previewUrl = urls.at(-1)!;
    const prev = draft.hands[id];
    const adding = mode.current === "add" && prev?.scanId && prev.result?.can_add_photo;
    const previews = adding ? [...prev.previews, ...urls] : urls;
    // Only apply a result if that photo is still the newest one for this player.
    const settle = (s: Partial<ScanState<HandScan>>) =>
      update((d) => {
        const cur = d.hands[id];
        if (cur?.previews.at(-1) !== previewUrl) return d;
        return { ...d, hands: { ...d.hands, [id]: { ...cur, ...s } } };
      });
    update((d) => ({
      ...d,
      hands: {
        ...d.hands,
        [id]: adding ? { ...prev, previews, status: "reading", error: undefined } : { previews, status: "reading" },
      },
    }));
    // mutateAsync (not mutate) so every in-flight photo settles, even after switching player.
    const read = adding
      ? add.mutateAsync({ scanId: prev.scanId!, images: files })
      : start.mutateAsync({ images: files, playerName: active.name, team: teamOf(game, id).team.key });
    read.then(
      (result) => settle({ scanId: result.scan_id, status: "done", result, error: undefined }),
      // An extra photo that fails leaves the scan's previous reading in place.
      (e: unknown) => settle({ status: adding ? "done" : "error", error: toShotError(e), ...(adding ? { previews: prev.previews } : {}) }),
    );
  };

  const goNext = () => {
    if (allDone) navigate(`/games/${game.id}/score/table`);
    else if (nextOpen) setActiveId(nextOpen.id);
  };

  const outName = playerName(game, draft.wentOut);
  const relation =
    partnerOf(game, draft.wentOut).id === active.id
      ? `${possessive(outName)} partner.`
      : `Team ${teamOf(game, active.id).team.name}.`;

  return (
    <Screen>
      <GameTopBar back={`/games/${game.id}/score/went-out`} right="3 of 5" />
      <StepBar total={5} current={3} />

      <div className="flex flex-col gap-2 px-6 pt-[22px] pb-[18px]">
        <h1 className="font-serif text-[28px] leading-[1.2] font-normal tracking-[-0.01em]">
          Photo of <Em>{possessive(active.name)}</Em> hand
        </h1>
        <p className="text-sm leading-normal text-subtle">{relation} Spread the cards face up so every corner shows.</p>
      </div>

      <Viewfinder shot={shot} name={active.name} />

      {shot?.status === "done" && shot.result?.photo_requests.length && shot.result.can_add_photo ? (
        <div className="mx-6 mt-3 flex items-center gap-3 rounded-xl border border-line bg-white py-2.5 pr-2.5 pl-4">
          <span className="flex-1 text-[13px] leading-[1.4]">{shot.result.photo_requests[0]}</span>
          <button
            type="button"
            onClick={() => pick("add")}
            className="flex h-10 shrink-0 items-center gap-1.5 rounded-[10px] bg-accent px-3.5 text-[13px] font-semibold text-white hover:bg-accent-hover"
          >
            <Plus size={16} />
            Add photo
          </button>
        </div>
      ) : null}

      {shot?.status === "done" && shot.scanId && (
        <div className="mx-6 mt-2 flex flex-col">
          <HandFeedback
            key={shot.scanId}
            scanId={shot.scanId}
            onFixed={(r) => update((d) => ({ ...d, hands: { ...d.hands, [active.id]: { ...d.hands[active.id]!, result: r } } }))}
          />
        </div>
      )}

      <div className="flex justify-center px-6 pt-1">
        <button
          type="button"
          onClick={() => navigate(`/games/${game.id}/score/table`)}
          className="h-10 px-2 text-[13px] font-semibold text-accent-deep hover:text-ink"
        >
          Skip racks: hands were counted into the board
        </button>
      </div>

      <div role="tablist" aria-label="Hands to photograph" className="flex flex-wrap items-center justify-center gap-2 px-6 pt-[18px]">
        {order.map((p) => (
          <PlayerChip key={p.id} player={p} side={teamOf(game, p.id).teamIndex} active={p.id === active.id} status={draft.hands[p.id]?.status} onClick={() => setActiveId(p.id)} />
        ))}
      </div>

      <div className="mt-auto grid grid-cols-3 items-center px-8 pt-6 pb-[calc(34px+env(safe-area-inset-bottom))]">
        <RoundAction label="Retake" disabled={!shot || shot.status === "reading"} onClick={() => pick("new")} className="justify-self-start">
          <Retry size={22} />
        </RoundAction>

        <button
          type="button"
          aria-label={shot ? `Retake photo of ${possessive(active.name)} hand` : `Take or choose a photo of ${possessive(active.name)} hand`}
          onClick={() => pick("new")}
          disabled={shot?.status === "reading"}
          className="flex size-[78px] items-center justify-center justify-self-center rounded-full border-4 border-ink disabled:opacity-40"
        >
          <span className="size-[62px] rounded-full bg-accent" />
        </button>
        <PhotoInput ref={input} label={`Photo of ${possessive(active.name)} hand`} onPick={onPick} />

        <RoundAction
          label={allDone ? "Done" : "Next"}
          disabled={shot?.status !== "done"}
          onClick={goNext}
          className="justify-self-end"
          primary={shot?.status === "done"}
        >
          {allDone ? <Check size={22} /> : <ArrowRight size={22} />}
        </RoundAction>
      </div>
    </Screen>
  );
}

function HandFeedback({ scanId, onFixed }: { scanId: string; onFixed: (r: HandScan) => void }) {
  const feedback = useScanFeedback("hand", scanId);
  return (
    <FeedbackBox
      prompt="Cards wrong? Tell us"
      placeholder="e.g. The third card is the 9 of spades, not the 6, and there's no 5 of hearts."
      busy={feedback.isPending}
      error={feedback.error?.message}
      onSend={(note) => feedback.mutateAsync(note).then(onFixed)}
    />
  );
}

function Viewfinder({ shot, name }: { shot?: ScanState<HandScan>; name: string }) {
  const result = shot?.result;
  const cards = result?.cards ?? [];
  const n = cards.length;
  const step = n > 1 ? Math.min(44, 250 / (n - 1)) : 0;
  const unsure = result?.low_confidence_count ?? 0;
  const preview = shot?.previews.at(-1);

  const label =
    shot?.status === "done"
      ? `Photo of ${possessive(name)} hand: ${n} cards found${unsure ? `, ${unsure} unsure` : ""}.`
      : shot?.status === "reading"
        ? "Reading the cards…"
        : shot?.status === "error"
          ? `Couldn't read this photo. ${shot.error?.message}`
          : "No photo yet.";

  return (
    <div role="img" aria-label={label} className="relative mx-6 h-[352px] shrink-0 overflow-hidden rounded-[20px] bg-ink shadow-dark">
      {preview && (
        <img
          src={preview}
          alt=""
          className={cx("absolute inset-0 size-full object-cover transition-opacity", shot?.status === "done" ? "opacity-25" : "opacity-70")}
        />
      )}
      {(["top-4 left-4 border-t-3 border-l-3 rounded-tl-[10px]", "top-4 right-4 border-t-3 border-r-3 rounded-tr-[10px]", "bottom-4 left-4 border-b-3 border-l-3 rounded-bl-[10px]", "bottom-4 right-4 border-b-3 border-r-3 rounded-br-[10px]"] as const).map((c) => (
        <div key={c} aria-hidden="true" className={cx("absolute size-7 border-white", c)} />
      ))}

      <div className="absolute top-[30px] flex w-full justify-center px-12">
        {shot?.status === "reading" && (
          <Badge>
            <Spinner className="size-3 border-[1.5px] text-accent" />
            Reading cards…
          </Badge>
        )}
        {shot?.status === "done" && (
          <Badge>
            <span className="size-2 rounded-full bg-accent" />
            {n} cards found · −{rackValue(cards)}
            {unsure > 0 && <span className="text-[#B45309]">· {unsure} unsure</span>}
          </Badge>
        )}
        {shot?.status === "error" && (
          <Badge>
            <span className="size-2 rounded-full bg-[#F59E0B]" />
            Couldn't read this one
          </Badge>
        )}
      </div>

      {shot?.status === "done" && (
        <div aria-hidden="true" className="absolute top-32 left-1/2" style={{ marginLeft: -((n - 1) * step + 60) / 2 }}>
          {cards.map((c, i) => {
            const t = n > 1 ? i / (n - 1) - 0.5 : 0; // -0.5 … 0.5
            return (
              <PlayingCard
                key={i}
                rank={c.rank}
                suit={c.suit}
                ring={c.confidence === "low" ? "unsure" : "found"}
                style={{ left: i * step, transform: `rotate(${t * 20}deg) translateY(${Math.abs(t) * 20}px)` }}
              />
            );
          })}
        </div>
      )}

      {!shot && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 px-10 text-center">
          <span className="flex size-14 items-center justify-center rounded-full bg-white/10 text-on-ink">
            <Camera size={26} />
          </span>
          <span className="text-sm text-on-ink">Tap the shutter to take a photo or choose one from your library.</span>
        </div>
      )}

      <div className="absolute bottom-6 flex w-full flex-col items-center gap-2.5 px-8 text-center">
        <span className="line-clamp-3 text-xs leading-[1.4] text-on-ink">
          {shot?.error
            ? shot.error.message
            : shot?.status === "done"
              ? (result?.photo_requests[0] ??
                result?.notes ??
                (unsure ? "Cards with an amber outline were hard to read; we'll ask about them at the end." : "Looks good."))
              : shot?.status === "reading"
                ? "This takes a few seconds."
                : null}
        </span>
      </div>
    </div>
  );
}

function Badge({ children }: { children: React.ReactNode }) {
  return (
    <span className="flex items-center gap-2 rounded-full bg-white py-[7px] pr-3 pl-2.5 text-[13px] font-semibold text-ink">
      {children}
    </span>
  );
}

function PlayerChip({ player, side, active, status, onClick }: {
  player: Player;
  side: 0 | 1;
  active: boolean;
  status?: ScanState<unknown>["status"];
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cx(
        "flex h-8 items-center gap-1.5 rounded-full pr-3 pl-1 text-[13px] font-semibold",
        active ? "bg-ink text-white" : "border border-line bg-white text-subtle",
      )}
    >
      <span
        className={cx(
          "flex size-6 items-center justify-center rounded-full text-[11px]",
          status === "done" ? "bg-accent text-white" : active ? (side === 0 ? "bg-accent text-white" : "bg-soft text-ink") : "bg-soft text-subtle",
        )}
      >
        {status === "done" ? <Check size={12} /> : player.name[0]?.toUpperCase()}
      </span>
      {player.name}
      {status === "done" && <span className="sr-only">(done)</span>}
    </button>
  );
}

function RoundAction({ label, children, className, primary, ...rest }: {
  label: string;
  primary?: boolean;
} & React.ComponentProps<"button">) {
  return (
    <div className={cx("flex flex-col items-center gap-1.5", className)}>
      <button
        type="button"
        aria-label={label}
        className={cx(
          "flex size-[52px] items-center justify-center rounded-full disabled:opacity-35",
          primary ? "bg-accent text-white shadow-cta" : "border border-line bg-white text-ink",
        )}
        {...rest}
      >
        {children}
      </button>
      <span aria-hidden="true" className="text-xs text-subtle">
        {label}
      </span>
    </div>
  );
}
