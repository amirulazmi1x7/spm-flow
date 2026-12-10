// Practice screen: the question paper's pages on the left, answer boxes on the right.
//
// - Autosave: each answer is saved ~0.8 s after typing stops, on leaving the box,
//   before marking, and when leaving the page. Saves for one box run in order.
// - "Mark this question" (each answered part of it) and "Mark whole paper" queue marking jobs,
//   then the screen polls GET /attempts/{id}/status every 1 s for 5 s, then
//   every 2 s, until nothing is queued or marking.
// - Only "text" sub-questions are marked; drawings, tables and graphs are shown
//   with a note. Spellcheck is off: SPM answers are handwritten and some schemes
//   reject misspelled key terms.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { delay, motionOn, useReveal } from "../../components/motion/useReveal";

type Attempt = Schemas["AttemptDetail"];
type Paper = Schemas["PaperDetail"];
type Question = Schemas["QuestionOut"];
type SubQuestion = Schemas["SubQuestionOut"];
type MarkingStatus = Schemas["AnswerOut"]["marking_status"];

const AUTOSAVE_MS = 800;
const MAX_LENGTH = 3000;

interface Box {
  body: string; // what is in the box
  saved: string; // what the server has
  saving: boolean;
  saveError: string | null;
  answerId: number | null;
  version: number | null;
  status: MarkingStatus | null; // null: never answered
  marksAwarded: number | null;
  failure: string | null; // why it couldn't be marked
  markError: string | null; // why the Mark request was refused
}

const EMPTY_BOX: Box = {
  body: "",
  saved: "",
  saving: false,
  saveError: null,
  answerId: null,
  version: null,
  status: null,
  marksAwarded: null,
  failure: null,
  markError: null,
};

function message(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

const busyMarking = (s: MarkingStatus | null) => s === "queued" || s === "marking";

export default function Practice() {
  const { attemptId: idParam } = useParams();
  const attemptId = Number(idParam);

  const [load, setLoad] = useState<
    { status: "loading" } | { status: "error"; message: string } | { status: "ok"; attempt: Attempt; paper: Paper }
  >({ status: "loading" });
  const [boxes, setBoxes] = useState<Record<number, Box>>({});
  const [current, setCurrent] = useState(0); // index into paper.questions
  const [lastSaved, setLastSaved] = useState<Date | null>(null);
  const [bulk, setBulk] = useState<{ busy: boolean; note: string | null; error: string | null }>({
    busy: false,
    note: null,
    error: null,
  });

  // The latest boxes, for timers and async code that outlive a render.
  const boxesRef = useRef(boxes);
  boxesRef.current = boxes;
  const timers = useRef(new Map<number, number>());
  const saveChains = useRef(new Map<number, Promise<void>>());
  const pollTimer = useRef<number | null>(null);
  const pollStarted = useRef(0);
  const unmounted = useRef(false);
  const pagesRef = useRef<HTMLElement>(null);
  const answersRef = useRef<HTMLElement>(null);

  const closed = load.status === "ok" && load.attempt.status === "closed";

  const patch = useCallback((subId: number, change: Partial<Box>) => {
    setBoxes((prev) => ({ ...prev, [subId]: { ...(prev[subId] ?? EMPTY_BOX), ...change } }));
  }, []);

  // --- status polling -------------------------------------------------------------------------

  const poll = useCallback(async () => {
    pollTimer.current = null;
    let stillMarking = true;
    try {
      const status = await unwrap(
        api.GET("/api/attempts/{attempt_id}/status", { params: { path: { attempt_id: attemptId } } }),
      );
      if (unmounted.current) return;
      setBoxes((prev) => {
        const next = { ...prev };
        for (const s of status.sub_questions) {
          const box = next[s.sub_question_id] ?? EMPTY_BOX;
          // A newer local edit wins over an older version's status.
          if (box.version != null && s.version != null && s.version < box.version) continue;
          next[s.sub_question_id] = {
            ...box,
            answerId: s.answer_id,
            version: s.version,
            status: s.marking_status,
            marksAwarded: s.marks_awarded,
            failure: s.failure_message,
          };
        }
        return next;
      });
      stillMarking = status.still_marking;
      if (!stillMarking) setBulk((b) => ({ ...b, note: null }));
    } catch {
      // A missed poll is retried on the next tick.
    }
    if (stillMarking && !unmounted.current) {
      const elapsed = Date.now() - pollStarted.current;
      pollTimer.current = window.setTimeout(poll, elapsed < 5000 ? 1000 : 2000);
    }
  }, [attemptId]);

  const startPolling = useCallback(() => {
    pollStarted.current = Date.now();
    if (pollTimer.current != null) window.clearTimeout(pollTimer.current);
    pollTimer.current = window.setTimeout(poll, 1000);
  }, [poll]);

  // --- loading --------------------------------------------------------------------------------

  useEffect(() => {
    unmounted.current = false;
    if (!Number.isInteger(attemptId) || attemptId <= 0) {
      setLoad({ status: "error", message: "Attempt not found." });
      return;
    }
    (async () => {
      try {
        const attempt = await unwrap(
          api.GET("/api/attempts/{attempt_id}", { params: { path: { attempt_id: attemptId } } }),
        );
        const paper = await unwrap(
          api.GET("/api/papers/{paper_id}", { params: { path: { paper_id: attempt.paper.id } } }),
        );
        if (unmounted.current) return;
        const initial: Record<number, Box> = {};
        for (const a of attempt.answers) {
          initial[a.sub_question_id] = {
            ...EMPTY_BOX,
            body: a.body,
            saved: a.body,
            answerId: a.answer_id,
            version: a.version,
            status: a.marking_status,
            marksAwarded: a.marks_awarded,
          };
        }
        setBoxes(initial);
        setLoad({ status: "ok", attempt, paper });
        if (attempt.answers.some((a) => busyMarking(a.marking_status))) startPolling();
        // Failure messages only come with the status endpoint.
        else if (attempt.answers.some((a) => a.marking_status === "failed")) void poll();
      } catch (err) {
        if (!unmounted.current) setLoad({ status: "error", message: message(err, "Couldn't open this attempt.") });
      }
    })();
    return () => {
      unmounted.current = true;
      if (pollTimer.current != null) window.clearTimeout(pollTimer.current);
    };
  }, [attemptId, poll, startPolling]);

  // --- saving ---------------------------------------------------------------------------------

  /** Save one box now (after any save already running for it). Resolves when the server has it. */
  const save = useCallback(
    (subId: number): Promise<void> => {
      const timer = timers.current.get(subId);
      if (timer != null) {
        window.clearTimeout(timer);
        timers.current.delete(subId);
      }
      const previous = saveChains.current.get(subId) ?? Promise.resolve();
      const next = previous.then(async () => {
        const box = boxesRef.current[subId] ?? EMPTY_BOX;
        if (box.body === box.saved) return;
        const body = box.body;
        patch(subId, { saving: true, saveError: null });
        try {
          const answer = await unwrap(
            api.PUT("/api/attempts/{attempt_id}/answers/{sub_question_id}", {
              params: { path: { attempt_id: attemptId, sub_question_id: subId } },
              body: { body },
            }),
          );
          boxesRef.current = {
            ...boxesRef.current,
            [subId]: { ...(boxesRef.current[subId] ?? EMPTY_BOX), saved: answer.body },
          };
          patch(subId, {
            saving: false,
            saved: answer.body,
            answerId: answer.answer_id,
            version: answer.version,
            status: answer.marking_status,
            marksAwarded: answer.marks_awarded,
            failure: null,
          });
          setLastSaved(new Date());
        } catch (err) {
          patch(subId, { saving: false, saveError: message(err, "Couldn't save. Check your connection.") });
          throw err;
        }
      });
      const settled = next.catch(() => undefined);
      saveChains.current.set(subId, settled);
      return next;
    },
    [attemptId, patch],
  );

  function edit(subId: number, body: string) {
    boxesRef.current = { ...boxesRef.current, [subId]: { ...(boxesRef.current[subId] ?? EMPTY_BOX), body } };
    patch(subId, { body, markError: null });
    const timer = timers.current.get(subId);
    if (timer != null) window.clearTimeout(timer);
    timers.current.set(
      subId,
      window.setTimeout(() => void save(subId).catch(() => undefined), AUTOSAVE_MS),
    );
  }

  // Save anything pending when leaving the screen; warn if a save can't finish.
  useEffect(() => {
    const pending = () => Object.values(boxesRef.current).some((b) => b.body !== b.saved);
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (pending()) e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    const timerMap = timers.current;
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      for (const subId of timerMap.keys()) void save(subId).catch(() => undefined);
    };
  }, [save]);

  // --- marking --------------------------------------------------------------------------------

  async function mark(subId: number) {
    patch(subId, { markError: null });
    try {
      await save(subId);
      const queued = await unwrap(
        api.POST("/api/attempts/{attempt_id}/sub-questions/{sub_question_id}/mark", {
          params: { path: { attempt_id: attemptId, sub_question_id: subId } },
        }),
      );
      patch(subId, { status: "queued", answerId: queued.answer_id, failure: null });
      startPolling();
    } catch (err) {
      patch(subId, { markError: message(err, "Couldn't start marking. Please try again.") });
    }
  }

  async function markAllWritten() {
    setBulk({ busy: true, note: null, error: null });
    try {
      const pendingIds = Object.keys(boxesRef.current).map(Number);
      await Promise.all(pendingIds.map((id) => save(id)));
      const result = await unwrap(
        api.POST("/api/attempts/{attempt_id}/mark-written", { params: { path: { attempt_id: attemptId } } }),
      );
      for (const q of result.queued) {
        patch(q.sub_question_id, { status: "queued", answerId: q.answer_id, failure: null, markError: null });
      }
      setBulk({
        busy: false,
        error: null,
        note:
          result.queued.length === 0
            ? "Nothing new to mark. Write an answer, or edit a marked one, first."
            : `Marking ${result.queued.length} answer${result.queued.length === 1 ? "" : "s"}…`,
      });
      if (result.queued.length > 0) startPolling();
    } catch (err) {
      setBulk({ busy: false, note: null, error: message(err, "Couldn't start marking. Please try again.") });
    }
  }

  /** Mark every part of a question that has an answer and isn't marked in its current wording. */
  async function markQuestion(q: Question) {
    for (const s of q.sub_questions) {
      if (canMarkBox(s, boxesRef.current[s.id] ?? EMPTY_BOX)) await mark(s.id);
    }
  }

  // --- layout helpers -------------------------------------------------------------------------

  const paper = load.status === "ok" ? load.paper : null;
  const questions = useMemo(() => paper?.questions ?? [], [paper]);
  const rootRef = useRef<HTMLDivElement>(null);
  useReveal(rootRef, load.status === "ok");

  // "Page N of M": the last page whose top has passed the top of the paper column.
  const [pageNo, setPageNo] = useState(1);
  useEffect(() => {
    const col = pagesRef.current;
    if (!col) return;
    const onScroll = () => {
      const top = col.getBoundingClientRect().top + 40;
      let n = 1;
      col.querySelectorAll<HTMLElement>("[data-page]").forEach((el) => {
        if (el.getBoundingClientRect().top <= top) n = Number(el.dataset.page);
      });
      setPageNo(n);
    };
    col.addEventListener("scroll", onScroll, { passive: true });
    return () => col.removeEventListener("scroll", onScroll);
  }, [load.status]);

  // The page scrolls; the paper column is pinned beside the answers and scrolls on its own.
  function showQuestion(index: number) {
    if (index < 0 || index >= questions.length) return;
    setCurrent(index);
    const behavior = motionOn() ? "smooth" : "auto";
    // Back to the top of the new question if we had scrolled down the answers. Instant: the
    // content changes anyway, and Chrome drops a smooth window scroll started alongside the
    // paper column's smooth scroll.
    const answers = answersRef.current;
    if (answers && answers.getBoundingClientRect().top < 0) {
      window.scrollBy({ top: answers.getBoundingClientRect().top, behavior: "auto" });
    }
    // Scroll only the paper column (not the window) to the question's first page.
    const col = pagesRef.current;
    const first = questions[index]?.question_pages[0];
    const fig = first != null ? col?.querySelector<HTMLElement>(`[data-page="${first}"]`) : null;
    if (col && fig) {
      const offset = fig.getBoundingClientRect().top - col.getBoundingClientRect().top + col.scrollTop - 16;
      col.scrollTo({ top: offset, behavior });
    }
  }

  if (load.status === "loading") return <FullPageMessage>Loading the paper…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty" style={{ margin: 24 }}>
        <p role="alert">{load.message}</p>
        <Link className="btn quiet" to="/student/biology">
          Back to papers
        </Link>
      </div>
    );
  }

  const { attempt } = load;
  const p = load.paper;
  const question = questions[current];
  const anySaving = Object.values(boxes).some((b) => b.saving || b.body !== b.saved);
  const saveFailed = Object.values(boxes).some((b) => b.saveError);
  const many = questions.length > 1;
  const qMarking = question?.sub_questions.some((s) => busyMarking(boxes[s.id]?.status ?? null)) ?? false;
  const qCanMark = question?.sub_questions.some((s) => canMarkBox(s, boxes[s.id] ?? EMPTY_BOX)) ?? false;
  const topic = question?.sub_questions.find((s) => s.topic)?.topic?.chapter_title;

  const arrows = (cls: string) => (
    <>
      <button
        type="button"
        className={`prac-arrow prev ${cls}`}
        aria-label="Previous question"
        disabled={current === 0}
        onClick={() => showQuestion(current - 1)}
      >
        <Chevron dir="left" />
      </button>
      <button
        type="button"
        className={`prac-arrow next ${cls}`}
        aria-label="Next question"
        disabled={current === questions.length - 1}
        onClick={() => showQuestion(current + 1)}
      >
        <Chevron dir="right" />
      </button>
    </>
  );

  return (
    <div className="practice" ref={rootRef}>
      <div className="prac-toolbar">
        <Link className="btn icon-btn" to="/student/biology" aria-label="Back to papers">
          <svg
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M19 12H5" />
            <path d="m11 6-6 6 6 6" />
          </svg>
        </Link>
        <div className="prac-title">
          <p className="prac-kicker">Biology · Paper {p.paper_code.split("/")[1] ?? p.paper_code}</p>
          <h1>
            {p.source} {p.year}
          </h1>
        </div>
        <span className={`prac-save${saveFailed ? " failed" : ""}`} role="status">
          {saveFailed
            ? "Not saved"
            : anySaving
              ? "Saving…"
              : lastSaved
                ? `✓ Saved ${lastSaved.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`
                : ""}
        </span>
        {(attempt.progress.marked > 0 || Object.values(boxes).some((b) => b.status === "marked")) && (
          <Link className="prac-results" to={`/student/attempts/${attempt.id}/results?q=${question?.number ?? 1}`}>
            Results →
          </Link>
        )}
        {!closed && (
          <button type="button" className="btn ghost" disabled={bulk.busy} onClick={markAllWritten}>
            {bulk.busy ? "Starting…" : "Mark whole paper"}
          </button>
        )}
        {(bulk.note || bulk.error) && (
          <p className={bulk.error ? "prac-bulk error" : "prac-bulk"} role={bulk.error ? "alert" : undefined}>
            {bulk.error ?? bulk.note}
          </p>
        )}
      </div>

      {closed && (
        <p className="prac-closed">
          This attempt is closed, so it's read-only. Start the paper again from the library to practise it.
        </p>
      )}

      <div className="prac-work">
        <section className="prac-paper" ref={pagesRef} aria-label="Question paper" data-reveal data-onload>
          <p className="prac-pageno">
            {p.question_page_count > 0 ? (
              <>
                Page <b>{pageNo}</b> of {p.question_page_count}
              </>
            ) : (
              "No pages"
            )}
          </p>
          <div className="prac-pages">
            {p.question_page_count === 0 && <p className="prac-nopages">The pages of this paper aren't available.</p>}
            {Array.from({ length: p.question_page_count }, (_, i) => i + 1).map((n) => (
              <PageImage key={n} paperId={p.id} pageNo={n} />
            ))}
          </div>
        </section>

        <section
          className="prac-answers"
          ref={answersRef}
          aria-label="Your answers"
          data-reveal
          data-onload
          style={delay(120)}
        >
          {question ? (
            <>
              <div className="prac-qhead">
                <div>
                  <h2>
                    Question {question.number} <span>of {questions.length}</span>
                  </h2>
                  {topic && <p className="prac-topic">{topic}</p>}
                </div>
                {!closed && (
                  <button
                    type="button"
                    className="btn pen lg"
                    disabled={qMarking || !qCanMark}
                    onClick={() => void markQuestion(question)}
                  >
                    <svg
                      width="18"
                      height="18"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth={2.4}
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="m5 12 5 5 9-10" />
                    </svg>
                    {qMarking ? "Marking…" : "Mark this question"}
                  </button>
                )}
              </div>
              {question.stem && <p className="prac-stem">{question.stem}</p>}
              <div className="prac-fields">
                {question.sub_questions.map((sub) => (
                  <SubQuestionBlock
                    attemptId={attempt.id}
                    key={sub.id}
                    sub={sub}
                    box={boxes[sub.id] ?? EMPTY_BOX}
                    readOnly={closed}
                    onEdit={edit}
                    onBlur={(id) => void save(id).catch(() => undefined)}
                  />
                ))}
              </div>
              {attempt.progress.markable > 0 && (
                <p className="prac-hint">
                  Answer in English. Spellcheck is off on purpose: SPM answers are handwritten, and some schemes reject
                  misspelled terms.
                </p>
              )}
            </>
          ) : (
            <p className="prac-nopages">This paper has no questions yet.</p>
          )}
        </section>
      </div>

      {many && arrows("edge")}
      {many && (
        <nav className="prac-dock" aria-label="Questions">
          {arrows("in-dock")}
          {questions.map((q, i) => {
            const answered = q.sub_questions.some((s) => (boxes[s.id]?.body ?? "").trim() !== "");
            const isCurrent = i === current;
            return (
              <button
                key={q.id}
                type="button"
                className={`prac-dock-n${isCurrent ? " current" : answered ? " answered" : ""}`}
                aria-current={isCurrent ? "step" : undefined}
                aria-label={`Question ${q.number}, ${answered ? "answered" : "not answered"}`}
                onClick={() => showQuestion(i)}
              >
                {q.number}
              </button>
            );
          })}
        </nav>
      )}
    </div>
  );
}

/** A part can be marked when it is written, has an answer, isn't being marked, and its current
 *  wording isn't marked yet. */
function canMarkBox(sub: SubQuestion, box: Box): boolean {
  if (!sub.markable || box.body.trim() === "" || busyMarking(box.status)) return false;
  return !(box.status === "marked" && box.body === box.saved);
}

function Chevron({ dir }: { dir: "left" | "right" }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={dir === "left" ? "m15 4-8 8 8 8" : "m9 4 8 8-8 8"} />
    </svg>
  );
}

function PageImage({ paperId, pageNo }: { paperId: number; pageNo: number }) {
  const [failed, setFailed] = useState(false);
  return (
    <figure className="prac-page" data-page={pageNo}>
      {failed ? (
        <p>Page {pageNo} couldn't be loaded.</p>
      ) : (
        <img
          src={`/api/papers/${paperId}/pages/${pageNo}`}
          alt={`Question paper, page ${pageNo}`}
          loading={pageNo <= 2 ? "eager" : "lazy"}
          onError={() => setFailed(true)}
        />
      )}
    </figure>
  );
}

interface SubProps {
  attemptId: number;
  sub: SubQuestion;
  box: Box;
  readOnly: boolean;
  onEdit: (subId: number, body: string) => void;
  onBlur: (subId: number) => void;
}

const NOT_MARKED_NOTE: Record<string, string> = {
  drawing: "This part asks for a drawing.",
  table: "This part asks you to complete a table.",
  graph: "This part asks you to draw a graph.",
  calculation: "This part asks for a calculation.",
};

function SubQuestionBlock({ attemptId, sub, box, readOnly, onEdit, onBlur }: SubProps) {
  const fieldId = `answer-${sub.id}`;
  const marks = `${sub.marks} mark${sub.marks === 1 ? "" : "s"}`;

  if (!sub.markable) {
    const kind = sub.answer_type[0].toUpperCase() + sub.answer_type.slice(1);
    return (
      <div className="prac-unmarked">
        <svg
          width="20"
          height="20"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth={1.8}
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M12 20h9" />
          <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
        </svg>
        <div>
          <p className="prac-unmarked-head">
            <b>
              {sub.label} {kind}
            </b>{" "}
            · not marked by the app
          </p>
          <p className="prac-unmarked-prompt">{sub.prompt}</p>
          <p className="prac-unmarked-note">
            {NOT_MARKED_NOTE[sub.answer_type] ?? "This part isn't a written answer."} Do it on paper, then compare it
            with the scheme yourself.
          </p>
        </div>
      </div>
    );
  }

  const inFlight = busyMarking(box.status);
  const edited = box.body !== box.saved;

  return (
    <div className={`prac-field state-${box.status ?? "new"}`}>
      <div className="prac-field-head">
        <label htmlFor={fieldId}>
          <b>{sub.label}</b> <span>{sub.prompt}</span>
        </label>
        <span className="prac-marks">{marks}</span>
      </div>
      <textarea
        id={fieldId}
        className={sub.marks >= 3 ? "h3" : sub.marks === 2 ? "h2" : "h1"}
        spellCheck={false}
        autoCorrect="off"
        autoCapitalize="off"
        maxLength={MAX_LENGTH}
        value={box.body}
        readOnly={readOnly || inFlight}
        placeholder={readOnly ? "" : "Type your answer"}
        onChange={(e) => onEdit(sub.id, e.target.value)}
        onBlur={() => onBlur(sub.id)}
      />
      <SubStatus
        box={box}
        edited={edited}
        marks={sub.marks}
        feedback={`/student/attempts/${attemptId}/results?sub=${sub.id}`}
      />
      {box.saveError && (
        <p className="form-error" role="alert">
          {box.saveError}
        </p>
      )}
      {box.markError && (
        <p className="form-error" role="alert">
          {box.markError}
        </p>
      )}
    </div>
  );
}

function SubStatus({ box, edited, marks, feedback }: { box: Box; edited: boolean; marks: number; feedback: string }) {
  let body: ReactNode = null;
  if (box.status === "queued") body = "Waiting to be marked…";
  else if (box.status === "marking") body = "Marking…";
  else if (box.status === "marked") {
    body = (
      <>
        <b>
          {box.marksAwarded ?? 0} / {marks}
        </b>{" "}
        {marks === 1 ? "mark" : "marks"} · <Link to={feedback}>See feedback</Link>
        {edited && <> · Edited: mark this question again to make version {(box.version ?? 1) + 1}</>}
      </>
    );
  } else if (box.status === "failed") {
    body = <span className="pen">Couldn't be marked · {box.failure ?? "Please try again."}</span>;
  } else if (box.version != null && box.version > 1) body = `Version ${box.version} · not marked yet`;
  else if (box.body.trim()) body = "Not marked yet";
  return <p className="prac-status">{body}</p>;
}
