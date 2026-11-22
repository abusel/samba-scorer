import { useRef, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { useIdentifyHand } from "../../api/hooks";
import type { IdentifyHandResponse, Player } from "../../api/types";
import { ArrowRight, Camera, Check, Retry } from "../../components/icons";
import { PhotoInput } from "../../components/PhotoInput";
import { PlayingCard } from "../../components/PlayingCard";
import { cx, Em, Screen, Spinner, StepBar } from "../../components/ui";
import { handValue } from "../../lib/cards";
import { partnerOf, playerName, possessive, teamOf } from "../../lib/game";
import { toShotError, useGameCtx, type Shot } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";
import { holders } from "./holders";

export default function HandPhotos() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const identify = useIdentifyHand();
  const input = useRef<HTMLInputElement>(null);

  const order = draft.wentOut ? holders(game, draft.wentOut) : [];
  const firstOpen = order.find((p) => draft.hands[p.id]?.status !== "done") ?? order[0];
  const [activeId, setActiveId] = useState(firstOpen?.id);

  if (!draft.wentOut) return <Navigate to={`/games/${game.id}/score/went-out`} replace />;

  const active = order.find((p) => p.id === activeId) ?? order[0]!;
  const shot = draft.hands[active.id];
  const idx = order.indexOf(active);
  const allDone = order.every((p) => draft.hands[p.id]?.status === "done");
  const nextOpen = order.find((p, i) => i > idx && draft.hands[p.id]?.status !== "done") ?? order.find((p) => draft.hands[p.id]?.status !== "done");

  const onPick = (file: File) => {
    const id = active.id;
    const base = { file, previewUrl: URL.createObjectURL(file) };
    // Only apply a result if that photo is still the current one for this player.
    const settle = (s: Shot<IdentifyHandResponse>) =>
      update((d) => (d.hands[id]?.file === file ? { ...d, hands: { ...d.hands, [id]: s } } : d));
    update((d) => ({ ...d, hands: { ...d.hands, [id]: { ...base, status: "reading" } } }));
    // mutateAsync (not mutate) so every in-flight photo settles, even after switching player.
    identify.mutateAsync(file).then(
      (result) => settle({ ...base, status: "done", result }),
      (e: unknown) => settle({ ...base, status: "error", error: toShotError(e) }),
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

      <div role="tablist" aria-label="Hands to photograph" className="flex flex-wrap items-center justify-center gap-2 px-6 pt-[18px]">
        {order.map((p) => (
          <PlayerChip key={p.id} player={p} side={teamOf(game, p.id).teamIndex} active={p.id === active.id} status={draft.hands[p.id]?.status} onClick={() => setActiveId(p.id)} />
        ))}
      </div>

      <div className="mt-auto grid grid-cols-3 items-center px-8 pt-6 pb-[calc(34px+env(safe-area-inset-bottom))]">
        <RoundAction label="Retake" disabled={!shot || shot.status === "reading"} onClick={() => input.current?.click()} className="justify-self-start">
          <Retry size={22} />
        </RoundAction>

        <button
          type="button"
          aria-label={shot ? `Retake photo of ${possessive(active.name)} hand` : `Take or choose a photo of ${possessive(active.name)} hand`}
          onClick={() => input.current?.click()}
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

function Viewfinder({ shot, name }: { shot?: Shot<IdentifyHandResponse>; name: string }) {
  const cards = shot?.result?.cards ?? [];
  const n = cards.length;
  const step = n > 1 ? Math.min(44, 250 / (n - 1)) : 0;
  const unsure = shot?.result?.low_confidence_count ?? 0;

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
      {shot && (
        <img
          src={shot.previewUrl}
          alt=""
          className={cx("absolute inset-0 size-full object-cover transition-opacity", shot.status === "done" ? "opacity-25" : "opacity-70")}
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
            {n} cards found · −{handValue(cards)}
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

      <div className="absolute bottom-10 flex w-full justify-center px-10 text-center">
        <span className="text-xs text-on-ink">
          {shot?.status === "error"
            ? shot.error?.message
            : shot?.status === "done"
              ? (shot.result?.notes ?? (unsure ? "Cards with an amber outline were hard to read. Retake if they look wrong." : "Looks good."))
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
  status?: Shot<unknown>["status"];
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
