import { useEffect } from "react";
import { Navigate, useNavigate } from "react-router";
import { useQuestions, useSubmitHand } from "../../api/hooks";
import type { FollowUpQuestion } from "../../api/types";
import { Minus, Plus } from "../../components/icons";
import { Avatar, Button, cx, Em, Footer, Intro, Screen, Sheet, Spinner, StepBar } from "../../components/ui";
import { useGameCtx } from "../game/context";
import { GameTopBar } from "../game/GameTopBar";
import { holders } from "./holders";

export default function Questions() {
  const { game, draft, update } = useGameCtx();
  const navigate = useNavigate();
  const questions = useQuestions(game.id, draft.wentOut);
  const submit = useSubmitHand(game.id);

  // Seed defaults once questions arrive, without clobbering earlier answers.
  useEffect(() => {
    if (!questions.data) return;
    update((d) => {
      const answers = { ...d.answers };
      for (const q of questions.data) if (!(q.id in answers)) answers[q.id] = q.default;
      return { ...d, answers };
    });
  }, [questions.data, update]);

  if (!draft.wentOut) return <Navigate to={`/games/${game.id}/score/went-out`} replace />;
  const wentOut = draft.wentOut;

  const setAnswer = (id: string, v: number | string) => update((d) => ({ ...d, answers: { ...d.answers, [id]: v } }));

  const tally = () => {
    const handJobs: Record<string, string> = {};
    for (const p of holders(game, wentOut)) {
      const job = draft.hands[p.id]?.result?.job_id;
      if (job) handJobs[p.id] = job;
    }
    submit.mutate(
      {
        body: {
          went_out_player_id: wentOut,
          perfect_30_player_ids: draft.perfect30,
          hand_job_ids: handJobs,
          table_photo_ids: Object.values(draft.table).flatMap((s) => (s.result ? [s.result.id] : [])),
          answers: draft.answers,
        },
        replaceNumber: draft.submittedHand ?? undefined,
      },
      {
        onSuccess: (hand) => {
          update((d) => ({ ...d, submittedHand: hand.number }));
          navigate(`/games/${game.id}/hands/${hand.number}`);
        },
      },
    );
  };

  const count = questions.data?.length ?? 0;
  const numberWord = ["No", "One", "Two", "Three", "Four", "Five"][count] ?? String(count);

  return (
    <Screen>
      <GameTopBar back={`/games/${game.id}/score/table`} right="5 of 5" />
      <StepBar total={5} current={5} />
      <Intro
        eyebrow="Almost there"
        title={
          count === 0 && questions.isSuccess ? (
            <>The photos covered <Em>everything</Em>.</>
          ) : (
            <>{questions.isSuccess ? numberWord : "A few"} {count === 1 ? "thing" : "things"} the photos <Em>can't</Em> see.</>
          )
        }
        className="[&_h1]:text-[28px] [&_h1]:leading-[1.22]"
      >
        Stacked piles only show their top card.
      </Intro>

      <Sheet className="pt-[22px]">
        {questions.isPending && (
          <div className="flex flex-1 items-center justify-center gap-3 text-sm text-subtle">
            <Spinner /> Checking the photos…
          </div>
        )}
        {questions.isError && (
          <div className="flex flex-col gap-3 rounded-xl border border-line p-4 text-sm">
            <span className="text-heart">{questions.error.message}</span>
            <Button variant="light" onClick={() => questions.refetch()}>
              Try again
            </Button>
          </div>
        )}
        {questions.data?.map((q) => (
          <QuestionCard key={q.id} q={q} value={draft.answers[q.id] ?? q.default} onChange={(v) => setAnswer(q.id, v)} />
        ))}

        {submit.isError && (
          <p role="alert" className="text-sm text-heart">
            Couldn't tally the hand. {submit.error.message}
          </p>
        )}

        <Footer>
          <Button disabled={!questions.isSuccess || submit.isPending} onClick={tally}>
            {submit.isPending ? <Spinner /> : "Tally the scores"}
          </Button>
        </Footer>
      </Sheet>
    </Screen>
  );
}

/** "{n}", "{rest}", "{n:one|many}", "{rest:one|many}" → text. */
function renderNote(template: string, vars: Record<string, number>): string {
  return template.replace(/\{(\w+)(?::([^|}]*)\|([^}]*))?\}/g, (_, name: string, one?: string, many?: string) => {
    const v = vars[name] ?? 0;
    return one !== undefined ? (v === 1 ? one : many!) : String(v);
  });
}

function QuestionCard({ q, value, onChange }: { q: FollowUpQuestion; value: number | string; onChange: (v: number | string) => void }) {
  const { game } = useGameCtx();
  const teamIndex = game.teams.findIndex((t) => t.id === q.team_id) as 0 | 1;
  const qid = `q-${q.id}`;

  return (
    <div className="flex flex-col gap-3.5 rounded-xl border border-line p-4">
      <div className="flex items-center gap-3">
        <Avatar name={game.teams[teamIndex]?.name ?? "?"} side={teamIndex} />
        <span className="flex flex-col gap-1">
          <span className="text-xs font-semibold text-subtle">{q.context}</span>
          <span id={qid} className="text-base leading-[1.3] font-semibold">
            {q.prompt}
          </span>
        </span>
      </div>

      {q.kind === "count" ? (
        <CountInput q={q} value={Number(value)} onChange={onChange} labelledBy={qid} />
      ) : (
        <div role="radiogroup" aria-labelledby={qid} className="grid grid-cols-2 gap-1.5 rounded-[10px] bg-quiet p-1">
          {q.options.map((o) => {
            const on = value === o.value;
            return (
              <button
                key={o.value}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => onChange(o.value)}
                className={cx(
                  "h-11 rounded-lg border text-sm font-semibold",
                  on ? "border-ink bg-ink text-white" : "border-transparent text-ink hover:bg-white",
                )}
              >
                {o.label}
              </button>
            );
          })}
        </div>
      )}

      {q.note && (
        <span className="text-xs leading-[1.4] text-subtle">
          {q.kind === "count" ? renderNote(q.note, { n: Number(value), rest: q.max - Number(value) }) : q.note}
        </span>
      )}
    </div>
  );
}

function CountInput({ q, value, onChange, labelledBy }: {
  q: Extract<FollowUpQuestion, { kind: "count" }>;
  value: number;
  onChange: (v: number) => void;
  labelledBy: string;
}) {
  const [one, many] = q.unit;
  const step = "flex size-12 items-center justify-center rounded-[10px] border border-line bg-white text-ink disabled:opacity-40";
  return (
    <div role="group" aria-labelledby={labelledBy} className="flex items-center justify-between rounded-[10px] bg-quiet p-2">
      <button type="button" aria-label={`One fewer ${one}`} className={step} disabled={value <= q.min} onClick={() => onChange(value - 1)}>
        <Minus />
      </button>
      <span className="flex flex-col items-center gap-1">
        <span aria-live="polite" className="font-serif text-[32px] leading-none font-bold tabular-nums">
          {value}
        </span>
        <span className="text-xs text-subtle">{value === 1 ? one : many}</span>
      </span>
      <button type="button" aria-label={`One more ${one}`} className={step} disabled={value >= q.max} onClick={() => onChange(value + 1)}>
        <Plus />
      </button>
    </div>
  );
}
