import { useNavigate } from "react-router";
import { useGames, useSignOut } from "../api/hooks";
import { Logo, PlayingCard } from "../components/PlayingCard";
import { Button, Em, LinkButton, Screen } from "../components/ui";
import { fmt, roundLabel } from "../lib/game";

const FAN = ["4", "5", "6", "7", "8", "9", "10"] as const;

export default function Welcome() {
  const games = useGames();
  const signOut = useSignOut();
  const navigate = useNavigate();
  const active = games.data?.find((g) => g.status === "active");

  return (
    <Screen className="relative">
      <header className="flex h-16 items-center justify-between px-6 pt-5">
        <Logo />
        {active && (
          <span className="rounded-full border border-line bg-white px-2.5 py-1.5 text-xs text-subtle">
            {roundLabel(active, active.next_round)}
          </span>
        )}
      </header>

      <div aria-hidden="true" className="relative h-[290px] shrink-0">
        <div className="absolute top-[26px] left-1/2 size-80 -translate-x-1/2 rounded-full border border-line" />
        <div className="absolute top-[66px] left-1/2 size-60 -translate-x-1/2 rounded-full border border-line-soft" />
        <div className="absolute top-[70px] left-1/2 -ml-[42px]">
          {FAN.map((rank, i) => (
            <PlayingCard
              key={rank}
              rank={rank}
              suit="hearts"
              size="lg"
              className="origin-[50%_190%]"
              style={{ transform: `rotate(${(i - 3) * 10}deg)` }}
            />
          ))}
        </div>
        <div className="absolute top-[246px] flex w-full justify-center">
          <span className="rounded-full bg-ink px-3 py-1.5 text-xs font-semibold text-white">Samba · 2,000</span>
        </div>
      </div>

      <main className="flex flex-col gap-3.5 px-6 pt-[18px]">
        <p className="text-[13px] font-semibold text-accent-deep">Samba, scored by photo</p>
        <h1 className="font-serif text-[34px] leading-[1.18] font-normal tracking-[-0.01em]">
          Snap the table.
          <br />
          We'll do the <Em>math</Em>.
        </h1>
        <p className="text-[15px] leading-normal text-subtle">
          Deal, play, then photograph the hands and melds. Samba Score counts every canasta and keeps the running total.
        </p>
      </main>

      <div className="mt-auto flex flex-col gap-2.5 px-6 pt-6 pb-[calc(32px+env(safe-area-inset-bottom))]">
        <LinkButton to="/new/team-1" className="h-[54px]">
          Start a new game
        </LinkButton>
        <Button
          variant="ghost"
          className="h-[54px]"
          onClick={() => navigate(active ? `/games/${active.id}/deal` : "/new/team-1?resume=1")}
        >
          {active
            ? `Resume ${active.teams[0].name} ${fmt(active.teams[0].score)} · ${active.teams[1].name} ${fmt(active.teams[1].score)}`
            : "Pick up a game in progress"}
        </Button>
        <button
          type="button"
          onClick={() => {
            signOut();
            navigate("/sign-in", { replace: true });
          }}
          className="h-11 text-[13px] text-subtle hover:text-ink">
          Sign out
        </button>
      </div>
    </Screen>
  );
}
