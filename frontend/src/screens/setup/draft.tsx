import { createContext, useContext, useState, type ReactNode } from "react";
import { Outlet } from "react-router";

export interface TeamDraft {
  name: string;
  score: string;
  p1: string;
  p2: string;
}

/** How the game ends: after a number of rounds (1-4) or when a team reaches a target. */
export interface EndDraft {
  type: "rounds" | "target";
  rounds: number;
  target: string;
}

interface NewGameDraft {
  teams: [TeamDraft, TeamDraft];
  /** Index into the seating order [t1p1, t2p1, t1p2, t2p2]. */
  dealer: number;
  end: EndDraft;
  setTeam: (i: 0 | 1, patch: Partial<TeamDraft>) => void;
  setDealer: (i: number) => void;
  setEnd: (patch: Partial<EndDraft>) => void;
}

const Ctx = createContext<NewGameDraft | null>(null);

export function useNewGameDraft() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useNewGameDraft outside NewGameLayout");
  return v;
}

const blank = (name: string): TeamDraft => ({ name, score: "0", p1: "", p2: "" });

/** Holds the two-step setup form so Back keeps what you typed. */
export function NewGameLayout({ children }: { children?: ReactNode }) {
  const [teams, setTeams] = useState<[TeamDraft, TeamDraft]>([blank("Us"), blank("Them")]);
  const [dealer, setDealer] = useState(0);
  const [end, setEndState] = useState<EndDraft>({ type: "rounds", rounds: 4, target: "10,000" });
  const setEnd = (patch: Partial<EndDraft>) => setEndState((e) => ({ ...e, ...patch }));
  const setTeam = (i: 0 | 1, patch: Partial<TeamDraft>) =>
    setTeams((t) => {
      const next = [...t] as [TeamDraft, TeamDraft];
      next[i] = { ...next[i], ...patch };
      return next;
    });
  return <Ctx.Provider value={{ teams, dealer, end, setTeam, setDealer, setEnd }}>{children ?? <Outlet />}</Ctx.Provider>;
}

/** "5,420" / "5420" / "" → 5420 / 0. Allows a leading minus (scores can go negative). */
export function parseScore(s: string): number {
  const n = Number(s.replace(/[^\d-]/g, ""));
  return Number.isFinite(n) ? n : 0;
}

export function formatScoreInput(s: string): string {
  const neg = s.trim().startsWith("-");
  const digits = s.replace(/\D/g, "").replace(/^0+(?=\d)/, "");
  if (!digits) return neg ? "-" : "";
  return (neg ? "-" : "") + Number(digits).toLocaleString("en-US");
}

export const teamLabel = (t: TeamDraft, i: 0 | 1) => t.name.trim() || `Team ${i + 1}`;
export const playerLabel = (name: string, n: 1 | 2) => name.trim() || `Player ${n}`;
