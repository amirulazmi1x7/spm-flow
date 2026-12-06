// Practice screen: the question paper's pages on the left, answer boxes on the right.
//
// - Autosave: each answer is saved ~0.8 s after typing stops, on leaving the box,
//   before marking, and when leaving the page. Saves for one box run in order.
// - Mark (one sub-question) and "Mark all written answers" queue marking jobs,
//   then the screen polls GET /attempts/{id}/status every 1 s for 5 s, then
//   every 2 s, until nothing is queued or marking.
// - Only "text" sub-questions are marked; drawings, tables and graphs are shown
//   with a note. Spellcheck is off: SPM answers are handwritten and some schemes
//   reject misspelled key terms.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";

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

  // --- layout helpers -------------------------------------------------------------------------

  const paper = load.status === "ok" ? load.paper : null;
  const questions = useMemo(() => paper?.questions ?? [], [paper]);

  function showQuestion(index: number) {
    setCurrent(index);
    const first = questions[index]?.question_pages[0];
    if (first != null) {
      pagesRef.current
        ?.querySelector(`[data-page="${first}"]`)
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  if (load.status === "loading") return <FullPageMessage>Loading the paper…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty" style={{ margin: 24 }}>
        <p role="alert">{load.message}</p>
        <Link className="btn quiet" to="/student">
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

  return (
    <div className="split practice">
      <section className="pane paper" ref={pagesRef} aria-label="Question paper">
        <div className="spread small muted page-caption">
          <span>
            {p.source} {p.year} · Biology {p.paper_code} · {p.question_page_count}{" "}
            {p.question_page_count === 1 ? "page" : "pages"}
          </span>
          <Link to="/student">Back to papers</Link>
        </div>
        {p.question_page_count === 0 && <div className="page empty">The pages of this paper aren't available.</div>}
        {Array.from({ length: p.question_page_count }, (_, i) => i + 1).map((n) => (
          <PageImage key={n} paperId={p.id} pageNo={n} />
        ))}
      </section>

      <section className="pane" aria-label="Your answers">
        <div className="toolbar">
          <div className="spread">
            <div className="row small" role="tablist" aria-label="Questions">
              <span className="muted">Question</span>
              {questions.map((q, i) => (
                <button
                  key={q.id}
                  type="button"
                  role="tab"
                  aria-selected={i === current}
                  className={`pill qpill ${i === current ? "info" : questionDone(q, boxes) ? "ok" : ""}`}
                  onClick={() => showQuestion(i)}
                >
                  {q.number}
                </button>
              ))}
            </div>
            <div className="row">
              <span className="tiny muted" role="status">
                {saveFailed
                  ? "Not saved"
                  : anySaving
                    ? "Saving…"
                    : lastSaved
                      ? `✓ Saved ${lastSaved.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`
                      : ""}
              </span>
              {attempt.progress.marked > 0 && (
                <Link className="btn quiet" to={`/student/attempts/${attempt.id}/results?q=${question?.number ?? 1}`}>
                  Results
                </Link>
              )}
              {!closed && (
                <button type="button" className="btn ghost" disabled={bulk.busy} onClick={markAllWritten}>
                  {bulk.busy ? "Starting…" : "Mark all written answers"}
                </button>
              )}
            </div>
          </div>
          {bulk.note && <p className="tiny muted" style={{ margin: "6px 0 0" }}>{bulk.note}</p>}
          {bulk.error && (
            <p className="form-error" role="alert" style={{ marginTop: 8 }}>
              {bulk.error}
            </p>
          )}
        </div>

        {closed && (
          <div className="warnbox" style={{ marginBottom: 12 }}>
            This attempt is closed, so it's read-only. Start the paper again from the library to practise it.
          </div>
        )}

        {attempt.progress.markable > 0 && (
          <p className="small muted">
            {attempt.progress.markable} answers here are marked by the app. Answer in English. Spellcheck is off, because
            SPM answers are handwritten and some schemes reject misspelled terms.
          </p>
        )}

        {question ? (
          <QuestionBlock
            attemptId={attempt.id}
            question={question}
            boxes={boxes}
            readOnly={closed}
            onEdit={edit}
            onBlur={(id) => void save(id).catch(() => undefined)}
            onMark={mark}
          />
        ) : (
          <div className="card empty">This paper has no questions yet.</div>
        )}

        {questions.length > 1 && (
          <div className="spread" style={{ marginTop: 16 }}>
            <button type="button" className="btn quiet sm" disabled={current === 0} onClick={() => showQuestion(current - 1)}>
              ◀ Question {questions[current - 1]?.number ?? ""}
            </button>
            <button
              type="button"
              className="btn quiet sm"
              disabled={current === questions.length - 1}
              onClick={() => showQuestion(current + 1)}
            >
              Question {questions[current + 1]?.number ?? ""} ▶
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

function questionDone(q: Question, boxes: Record<number, Box>): boolean {
  const markable = q.sub_questions.filter((s) => s.markable);
  return markable.length > 0 && markable.every((s) => boxes[s.id]?.status === "marked");
}

function PageImage({ paperId, pageNo }: { paperId: number; pageNo: number }) {
  const [failed, setFailed] = useState(false);
  return (
    <figure className="page page-image" data-page={pageNo}>
      {failed ? (
        <p className="muted small">Page {pageNo} couldn't be loaded.</p>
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

interface QuestionProps {
  attemptId: number;
  question: Question;
  boxes: Record<number, Box>;
  readOnly: boolean;
  onEdit: (subId: number, body: string) => void;
  onBlur: (subId: number) => void;
  onMark: (subId: number) => void;
}

function QuestionBlock({ attemptId, question, boxes, readOnly, onEdit, onBlur, onMark }: QuestionProps) {
  return (
    <>
      <h2 style={{ marginTop: 4 }}>Question {question.number}</h2>
      {question.stem && <p className="small stem">{question.stem}</p>}
      {question.sub_questions.map((sub) => (
        <SubQuestionBlock
          attemptId={attemptId}
          key={sub.id}
          sub={sub}
          box={boxes[sub.id] ?? EMPTY_BOX}
          readOnly={readOnly}
          onEdit={onEdit}
          onBlur={onBlur}
          onMark={onMark}
        />
      ))}
    </>
  );
}

interface SubProps {
  attemptId: number;
  sub: SubQuestion;
  box: Box;
  readOnly: boolean;
  onEdit: (subId: number, body: string) => void;
  onBlur: (subId: number) => void;
  onMark: (subId: number) => void;
}

const NOT_MARKED_NOTE: Record<string, string> = {
  drawing: "This part asks for a drawing.",
  table: "This part asks you to complete a table.",
  graph: "This part asks you to draw a graph.",
  calculation: "This part asks for a calculation.",
};

function SubQuestionBlock({ attemptId, sub, box, readOnly, onEdit, onBlur, onMark }: SubProps) {
  const fieldId = `answer-${sub.id}`;
  const marks = `${sub.marks} mark${sub.marks === 1 ? "" : "s"}`;

  if (!sub.markable) {
    return (
      <div className="answer-block">
        <div className="spread">
          <b>{sub.label}</b>
          <span className="pill">{sub.answer_type[0].toUpperCase() + sub.answer_type.slice(1)} · not marked by the app</span>
        </div>
        <p className="small">{sub.prompt}</p>
        <p className="small muted" style={{ margin: 0 }}>
          {NOT_MARKED_NOTE[sub.answer_type] ?? "This part isn't a written answer."} Do it on paper, then compare it with
          the scheme yourself.
        </p>
      </div>
    );
  }

  const inFlight = busyMarking(box.status);
  const edited = box.body !== box.saved;
  const blank = box.body.trim() === "";
  const alreadyMarked = box.status === "marked" && !edited;
  const canMark = !readOnly && !blank && !inFlight && !alreadyMarked;
  const markLabel =
    box.status === "marked" || box.status === "failed" ? "Mark again" : inFlight ? "Marking…" : "Mark";

  return (
    <div className={`answer-block state-${box.status ?? "new"}`}>
      <div className="spread">
        <label htmlFor={fieldId}>
          <b>{sub.label}</b>
        </label>
        <span className="tiny muted">{marks}</span>
      </div>
      <p className="small" id={`${fieldId}-prompt`}>
        {sub.prompt}
      </p>
      <textarea
        id={fieldId}
        aria-describedby={`${fieldId}-prompt`}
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
      <div className="spread answer-foot">
        <SubStatus box={box} edited={edited} marks={sub.marks} feedback={`/student/attempts/${attemptId}/results?sub=${sub.id}`} />
        {!readOnly && !alreadyMarked && (
          <button type="button" className="btn sm" disabled={!canMark} onClick={() => onMark(sub.id)}>
            {markLabel}
          </button>
        )}
      </div>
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
  if (box.status === "queued") return <span className="pill info">Waiting to be marked…</span>;
  if (box.status === "marking") return <span className="pill info">Marking…</span>;
  if (box.status === "marked") {
    return (
      <span className="row small">
        <span className="pill ok">
          {box.marksAwarded ?? 0} / {marks}
        </span>
        <Link to={feedback}>See feedback</Link>
        {edited && <span className="tiny muted">Edited: marking again makes version {(box.version ?? 1) + 1}</span>}
      </span>
    );
  }
  if (box.status === "failed") {
    return (
      <span className="row small">
        <span className="pill bad">Couldn't be marked</span>
        <span className="tiny muted">{box.failure ?? "Please try again."}</span>
      </span>
    );
  }
  if (box.version != null && box.version > 1) return <span className="tiny muted">Version {box.version} · not marked yet</span>;
  return <span className="tiny muted">{box.body.trim() ? "Not marked yet" : ""}</span>;
}
