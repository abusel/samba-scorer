import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import * as api from "../../api/endpoints";
import { useSaveRound, useScanFeedback } from "../../api/hooks";
import { FeedbackBox } from "../../components/FeedbackBox";
import type { AnswerValue, BoardQuestions, HandQuestions, Question, Rank, Suit } from "../../api/types";
import { Minus, Plus } from "../../components/icons";
import { Avatar, Button, cx, Em, Footer, Intro, Screen, Sheet, Spinner, StepBar } from "../../components/ui";
import { parseCardCode, SUIT_GLYPH } from "../../lib/cards";
import { superSambaChoice } from "../../lib/game";
import { useGameCtx } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";
import { holders } from "./holders";

interface Group {
  kind: "board" | "hand";
  scanId: string;
  title: string;
}

type Answers = Record<string, AnswerValue | null>;

export default function Questions() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const save = useSaveRound(game.id);
  const [tallyError, setTallyError] = useState<string | null>(null);
  /** Values picked on this screen, by scan then question, before or while they're saved. */
  const [local, setLocal] = useState<Record<string, Record<string, AnswerValue>>>({});

  const holding = draft.wentOut ? holders(game, draft.wentOut).filter((p) => draft.hands[p.id]?.scanId) : [];
  const groups: Group[] = [
    ...(draft.board?.scanId ? [{ kind: "board" as const, scanId: draft.board.scanId, title: "The table" }] : []),
    ...holding.map((p) => ({ kind: "hand" as const, scanId: draft.hands[p.id]!.scanId!, title: `${p.name}'s rack` })),
  ];

  const lists = useQueries({
    queries: groups.map((g) => ({
      queryKey: ["scans", g.scanId, "questions"],
      queryFn: (): Promise<BoardQuestions | HandQuestions> =>
        g.kind === "board" ? api.getBoardQuestions(g.scanId) : api.getHandQuestions(g.scanId),
    })),
  });

  const boardFeedback = useScanFeedback("board", draft.board?.scanId);
  const answer = useMutation({
    mutationFn: ({ group, answers }: { group: Group; answers: Answers }) =>
      group.kind === "board" ? api.answerBoard(group.scanId, answers) : api.answerHand(group.scanId, answers),
    onSuccess: (data, { group }) => qc.setQueryData(["scans", group.scanId, "questions"], data),
  });

  if (!draft.wentOut) return <Navigate to={`/games/${game.id}/score/went-out`} replace />;
  if (!draft.board?.scanId) return <Navigate to={`/games/${game.id}/score/table`} replace />;

  const loading = lists.some((l) => l.isPending);
  const failed = lists.find((l) => l.isError);
  const valueOf = (g: Group, q: Question): AnswerValue | null => local[g.scanId]?.[q.id] ?? q.answer ?? q.default;
  const setValue = (g: Group, q: Question, v: AnswerValue) =>
    setLocal((l) => ({ ...l, [g.scanId]: { ...l[g.scanId], [q.id]: v } }));

  const all = groups.flatMap((g, i) => (lists[i]?.data?.questions ?? []).map((q) => ({ g, q })));
  const count = all.length;

  const tally = async () => {
    setTallyError(null);
    try {
      // Save whatever's shown but not yet saved (suggested defaults, unsent picks).
      let unanswered = 0;
      for (const [i, g] of groups.entries()) {
        let qs = lists[i]?.data?.questions ?? [];
        // Saving answers can unlock follow-ups (some with a suggested default), so repeat
        // until nothing new is pending.
        for (let pass = 0; pass < 4; pass++) {
          const pending: Answers = {};
          for (const q of qs) {
            const v = valueOf(g, q);
            if (v !== null && v !== q.answer) pending[q.id] = v;
          }
          if (!Object.keys(pending).length) break;
          qs = (await answer.mutateAsync({ group: g, answers: pending })).questions;
        }
        unanswered += qs.filter((q) => q.answer === null).length;
      }
      if (unanswered) {
        setTallyError(`${unanswered} question${unanswered > 1 ? "s" : ""} still need${unanswered > 1 ? "" : "s"} an answer.`);
        return;
      }
      const n = draft.savedRound ?? game.next_round;
      const body = {
        board_scan_id: draft.board!.scanId!,
        hands: holding.map((p) => ({ player_id: p.id, scan_id: draft.hands[p.id]!.scanId! })),
        went_out_player_id: draft.wentOut,
        perfect_cut_player_ids: draft.perfect30,
        super_samba_round: superSambaChoice.get(game.id, n),
      };
      const round = await save.mutateAsync(
        draft.savedRound ? { number: draft.savedRound, body } : { body: { ...body, adjustments: [] } },
      );
      update((d) => ({ ...d, savedRound: round.number }));
      navigate(`/games/${game.id}/rounds/${round.number}`);
    } catch (e) {
      setTallyError(e instanceof Error ? e.message : "Something went wrong.");
    }
  };

  const numberWord = ["No", "One", "Two", "Three", "Four", "Five", "Six"][count] ?? String(count);
  const busy = answer.isPending || save.isPending;

  return (
    <Screen>
      <GameTopBar back={`/games/${game.id}/score/table`} right="5 of 5" />
      <StepBar total={5} current={5} />
      <Intro
        eyebrow="Almost there"
        title={
          !loading && count === 0 ? (
            <>The photos covered <Em>everything</Em>.</>
          ) : (
            <>{loading ? "A few" : numberWord} {count === 1 ? "thing" : "things"} the photos <Em>can't</Em> see.</>
          )
        }
        className="[&_h1]:text-[28px] [&_h1]:leading-[1.22]"
      >
        Stacked piles only show their top card, and some cards were hard to read.
      </Intro>

      <Sheet className="pt-[22px]">
        <FeedbackBox
          prompt="Questions don't make sense? Tell us what's on the table"
          placeholder="e.g. Them's melds are canastas of queens, 7s and 6s, not sambas. Our scoring piles are 2 sambas and 3 clean."
          busy={boardFeedback.isPending}
          error={boardFeedback.error?.message}
          waitHint="This takes about half a minute."
          onSend={(note) =>
            boardFeedback.mutateAsync(note).then((r) => {
              setLocal({});
              update((d) => (d.board ? { ...d, board: { ...d.board, result: r, status: "done", error: undefined } } : d));
            })
          }
        />
        {loading && (
          <div className="flex flex-1 items-center justify-center gap-3 text-sm text-subtle">
            <Spinner /> Checking the photos…
          </div>
        )}
        {failed && (
          <div className="flex flex-col gap-3 rounded-xl border border-line p-4 text-sm">
            <span className="text-heart">{failed.error?.message}</span>
            <Button variant="light" onClick={() => lists.forEach((l) => l.isError && l.refetch())}>
              Try again
            </Button>
          </div>
        )}

        {groups.map((g, i) => {
          const qs = lists[i]?.data?.questions ?? [];
          if (!qs.length) return null;
          return (
            <section key={g.scanId} className="flex flex-col gap-2.5">
              <h2 className="pt-1 text-[13px] font-semibold text-subtle">{g.title}</h2>
              {qs.map((q) => (
                <QuestionCard
                  key={q.id}
                  q={q}
                  value={valueOf(g, q)}
                  onChange={(v, send) => {
                    setValue(g, q, v);
                    if (send) answer.mutate({ group: g, answers: { [q.id]: v } });
                  }}
                />
              ))}
            </section>
          );
        })}

        {(tallyError || answer.isError) && (
          <p role="alert" className="text-sm text-heart">
            {tallyError ?? `Couldn't save that answer. ${answer.error?.message}`}
          </p>
        )}

        <Footer>
          <Button disabled={loading || !!failed || busy} onClick={tally}>
            {busy ? <Spinner /> : draft.savedRound ? "Update the scores" : "Tally the scores"}
          </Button>
        </Footer>
      </Sheet>
    </Screen>
  );
}

/** `send` is true when the answer should be saved right away (it may unlock follow-ups). */
function QuestionCard({ q, value, onChange }: {
  q: Question;
  value: AnswerValue | null;
  onChange: (v: AnswerValue, send: boolean) => void;
}) {
  const { game } = useGameCtx();
  const team = q.team ? game.teams.find((t) => t.key === q.team) : undefined;
  const qid = `q-${q.id.replace(/\W/g, "-")}`;

  return (
    <div className="flex flex-col gap-3.5 rounded-xl border border-line p-4">
      <div className="flex items-start gap-3">
        {team && <Avatar name={team.name} side={team.key === "A" ? 0 : 1} size={32} />}
        <span className="flex flex-col gap-1">
          <span id={qid} className="text-base leading-[1.3] font-semibold">
            {q.prompt}
          </span>
          {q.reason && <span className="text-xs leading-[1.4] text-subtle">{q.reason}</span>}
        </span>
      </div>

      {q.input === "number" && <CountInput q={q} value={typeof value === "number" ? value : null} onChange={onChange} labelledBy={qid} />}
      {q.input === "choice" && (
        <div
          role="radiogroup"
          aria-labelledby={qid}
          className={cx("grid gap-1.5 rounded-[10px] bg-quiet p-1", (q.options?.length ?? 0) > 4 ? "grid-cols-3" : "grid-cols-2")}
        >
          {q.options?.map((o) => (
            <Choice key={o.value} on={value === o.value} onClick={() => onChange(o.value, true)}>
              {o.label}
            </Choice>
          ))}
        </div>
      )}
      {q.input === "card" && <CardInput q={q} value={typeof value === "string" ? value : null} onChange={(v) => onChange(v, true)} labelledBy={qid} />}
    </div>
  );
}

function Choice({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={on}
      onClick={onClick}
      className={cx(
        "min-h-11 rounded-lg border px-2 text-sm font-semibold",
        on ? "border-ink bg-ink text-white" : "border-transparent text-ink hover:bg-white",
      )}
    >
      {children}
    </button>
  );
}

function CountInput({ q, value, onChange, labelledBy }: {
  q: Question;
  value: number | null;
  onChange: (v: number, send: boolean) => void;
  labelledBy: string;
}) {
  const min = q.min ?? 0;
  const max = q.max ?? 99;
  const shown = value ?? min;
  // Save after the taps settle, so quick +/+/+ sends one answer.
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const set = (v: number) => {
    onChange(v, false);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => onChange(v, true), 500);
  };
  const step = "flex size-12 items-center justify-center rounded-[10px] border border-line bg-white text-ink disabled:opacity-40";
  return (
    <div role="group" aria-labelledby={labelledBy} className="flex items-center justify-between rounded-[10px] bg-quiet p-2">
      <button type="button" aria-label="One fewer" className={step} disabled={shown <= min} onClick={() => set(shown - 1)}>
        <Minus />
      </button>
      <span aria-live="polite" className={cx("font-serif text-[32px] leading-none font-bold tabular-nums", value === null && "text-faint")}>
        {value ?? "–"}
      </span>
      <button type="button" aria-label="One more" className={step} disabled={value !== null && shown >= max} onClick={() => set(value === null ? min : shown + 1)}>
        <Plus />
      </button>
    </div>
  );
}

const RANKS: Rank[] = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "JOKER"];
const SUITS: Suit[] = ["hearts", "diamonds", "clubs", "spades"];
const SUIT_CODE: Record<Suit, string> = { hearts: "H", diamonds: "D", clubs: "C", spades: "S" };

/** The model's suggestions as chips, plus "Another card" to pick any rank and suit. */
function CardInput({ q, value, onChange, labelledBy }: {
  q: Question;
  value: string | null;
  onChange: (v: string) => void;
  labelledBy: string;
}) {
  const suggested = q.options ?? [];
  const isOther = value !== null && !suggested.some((o) => o.value === value);
  const [other, setOther] = useState(isOther);
  const current = value ? parseCardCode(value) : null;
  const [rank, setRank] = useState<Rank>(current?.rank ?? "A");
  const [suit, setSuit] = useState<Suit>(current?.suit ?? "hearts");
  const commit = (r: Rank, s: Suit) => onChange(r === "JOKER" ? "JOKER" : `${r}${SUIT_CODE[s]}`);
  const select = "h-11 flex-1 rounded-[10px] border border-line bg-white px-3 text-[15px] font-semibold";

  return (
    <div className="flex flex-col gap-2">
      <div role="radiogroup" aria-labelledby={labelledBy} className="grid grid-cols-3 gap-1.5 rounded-[10px] bg-quiet p-1">
        {suggested.map((o) => (
          <Choice
            key={o.value}
            on={!other && value === o.value}
            onClick={() => {
              setOther(false);
              onChange(o.value);
            }}
          >
            {o.label}
          </Choice>
        ))}
        <Choice
          on={other}
          onClick={() => {
            setOther(true);
            commit(rank, suit);
          }}
        >
          Another card
        </Choice>
      </div>
      {other && (
        <div className="flex gap-2">
          <select
            aria-label="Rank"
            className={select}
            value={rank}
            onChange={(e) => {
              setRank(e.target.value as Rank);
              commit(e.target.value as Rank, suit);
            }}
          >
            {RANKS.map((r) => (
              <option key={r} value={r}>
                {r === "JOKER" ? "Joker" : r}
              </option>
            ))}
          </select>
          {rank !== "JOKER" && (
            <select
              aria-label="Suit"
              className={select}
              value={suit}
              onChange={(e) => {
                setSuit(e.target.value as Suit);
                commit(rank, e.target.value as Suit);
              }}
            >
              {SUITS.map((s) => (
                <option key={s} value={s}>
                  {SUIT_GLYPH[s]} {s}
                </option>
              ))}
            </select>
          )}
        </div>
      )}
    </div>
  );
}
