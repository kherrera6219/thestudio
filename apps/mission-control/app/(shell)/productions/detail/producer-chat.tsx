"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { Icon } from "../../../components/icons";
import { OperatorAuthErrorAction } from "../../../components/operator-auth-error-action";
import { SystemMessage } from "../../../components/status";
import { StepProblem } from "../../../components/step-problem";
import { StopRun } from "../../../components/stop-run";
import {
  errorWords,
  sendProducerMessage,
  type StudioProducerConversation,
  type StudioProducerQuestion,
  type StudioRunningJob,
  type StudioStepProblem,
} from "../../../lib/api-client";
import { operatorRecoveryMessage } from "../../../lib/operator-auth-error";
import { answersMessage, optionParts, questionOptions, suggestedOption, takeIdea } from "../../../lib/producer";
import { JobProgress } from "./job-progress";

const WELCOME =
  "Hi, I'm your Producer. Tell me the idea in your own words, even if it's half formed. I'll ask about the choices that matter, write the brief as we talk, and tell you what it should cost before anything is made.";

const DECIDE_FOR_ME = "Use your recommendations for the rest.";

type SendInput = { message: string; answers?: Record<string, string> };

export function ProducerMessage({ children }: { children: React.ReactNode }) {
  return (
    <div className="chat-line chat-line-producer">
      <span className="chat-avatar">
        <Icon name="productions" size={16} />
      </span>
      <div className="chat-bubble">
        <strong className="chat-name">Producer</strong>
        {children}
      </div>
    </div>
  );
}

export function ChatTranscript({ chat }: { chat: NonNullable<StudioProducerConversation["chat"]> }) {
  return chat.map((line, index) =>
    line.role === "user" ? (
      <div key={index} className="chat-line chat-line-user">
        <div className="chat-bubble">
          <span className="sr-only">You: </span>
          <p>{line.content}</p>
        </div>
      </div>
    ) : (
      <ProducerMessage key={index}>
        <p>{line.content}</p>
      </ProducerMessage>
    ),
  );
}

function QuestionCards({
  questions,
  disabled,
  onSend,
}: {
  questions: StudioProducerQuestion[];
  disabled: boolean;
  onSend: (input: SendInput) => void;
}) {
  const [picked, setPicked] = useState<Record<string, string>>(() =>
    Object.fromEntries(questions.map((question) => [question.id, suggestedOption(question)])),
  );
  const [typed, setTyped] = useState<Record<string, string>>({});

  const answers = Object.fromEntries(
    questions
      .map((question) => [question.id, typed[question.id]?.trim() || picked[question.id] || ""])
      .filter(([, answer]) => answer),
  );
  const answered = Object.keys(answers).length;

  return (
    <form
      className="question-cards"
      aria-label="Questions from the Producer"
      onSubmit={(event) => {
        event.preventDefault();
        if (answered > 0) {
          onSend({ message: answersMessage(questions, answers), answers });
        }
      }}
    >
      {questions.map((question) => {
        const suggested = suggestedOption(question);
        const own = typed[question.id] ?? "";
        const options = questionOptions(question);
        return (
          <fieldset key={question.id} className="question-card" disabled={disabled}>
            <legend>{question.question}</legend>
            {question.impact && <p className="muted">{question.impact}</p>}
            {options.length > 0 && (
              <div className="question-options">
                {options.map((option) => {
                  const { name, detail } = optionParts(option);
                  return (
                    <label key={option} className="question-option">
                      <input
                        type="radio"
                        name={`question-${question.id}`}
                        checked={!own.trim() && picked[question.id] === option}
                        onChange={() => {
                          setPicked({ ...picked, [question.id]: option });
                          setTyped({ ...typed, [question.id]: "" });
                        }}
                      />
                      <span>
                        {name}
                        {option === suggested && <em className="question-suggested">Suggested</em>}
                        {detail && <small>{detail}</small>}
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
            <input
              className="question-own"
              aria-label={`Your own answer: ${question.question}`}
              value={own}
              onChange={(event) => setTyped({ ...typed, [question.id]: event.target.value })}
              placeholder={options.length > 0 ? "Something else" : "Your answer"}
              maxLength={500}
            />
          </fieldset>
        );
      })}
      <div className="inline-actions">
        <button type="submit" className="primary-button" disabled={disabled || answered === 0}>
          {questions.length === 1 ? "Send answer" : "Send answers"}
        </button>
        <button
          type="button"
          className="secondary-button"
          disabled={disabled}
          onClick={() => onSend({ message: DECIDE_FOR_ME, answers: suggestions(questions) })}
        >
          You decide the rest
        </button>
      </div>
    </form>
  );
}

/** The suggested options, so "you decide" fills the brief even when no model answers. */
function suggestions(questions: StudioProducerQuestion[]): Record<string, string> {
  return Object.fromEntries(
    questions.map((question) => [question.id, suggestedOption(question)]).filter(([, option]) => option),
  );
}

/** What is typed and sent. Nothing is lost when a turn breaks off or never gets through. */
function useTurns(
  productionId: string,
  isNew: boolean,
  problem: StudioStepProblem | null,
  onTurn: () => Promise<void>,
) {
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const startedRef = useRef(false);

  // The words go back in the box, also after a reload.
  const [returned, setReturned] = useState<string | null>(null);
  if (problem && problem.at !== returned) {
    setReturned(problem.at);
    if (!problem.asked.picked) {
      setMessage((current) => current || problem.asked.text);
    }
  }

  const send = useCallback(
    async ({ message: text, answers }: SendInput) => {
      setSending(text);
      setError(null);
      try {
        await sendProducerMessage(productionId, text, answers);
        await onTurn();
        return true;
      } catch (sendError) {
        setError(
          operatorRecoveryMessage(errorWords(sendError, "The Producer did not answer.")),
        );
        return false;
      } finally {
        setSending(null);
      }
    },
    [productionId, onTurn],
  );

  const sendTyped = useCallback(
    async (raw: string) => {
      const text = raw.trim();
      if (!text) {
        return;
      }
      setMessage("");
      if (!(await send({ message: text }))) {
        // It never got to the Producer.
        setMessage((current) => current || text);
      }
    },
    [send],
  );

  // An idea typed on Home or Productions opens the conversation.
  useEffect(() => {
    if (!isNew || startedRef.current) {
      return;
    }
    startedRef.current = true;
    const idea = takeIdea(productionId);
    if (idea) {
      queueMicrotask(() => void sendTyped(idea));
    }
  }, [isNew, productionId, sendTyped]);

  return { message, setMessage, sending, error, send, sendTyped };
}

export function ProducerChat({
  productionId,
  conversation,
  job,
  problem,
  disabled,
  onTurn,
  nextStep,
}: {
  productionId: string;
  conversation: StudioProducerConversation;
  /** The Producer is thinking about a message, from this page or another. */
  job: StudioRunningJob | null;
  /** The last message was not answered. */
  problem: StudioStepProblem | null;
  disabled: boolean;
  /** Called once a message is on its way, so the page can follow it. */
  onTurn: () => Promise<void>;
  /** What to press when the conversation has nothing left to ask. */
  nextStep?: React.ReactNode;
}) {
  const chat = conversation.chat ?? [];
  const questions = conversation.questions ?? [];
  const isNew = chat.length === 0;
  const { message, setMessage, sending, error, send, sendTyped } = useTurns(productionId, isNew, problem, onTurn);
  const thinking = sending ?? (job ? (job.asked?.text ?? "") : null);
  const blocked = disabled || thinking !== null;

  return (
    <section className="panel chat-panel" aria-label="Producer">
      <ChatLog chat={chat} thinking={thinking}>
        {questions.length > 0 && (
          // Only hidden while the Producer thinks: a turn that fails keeps what was picked.
          <div hidden={thinking !== null}>
            <QuestionCards
              key={chat.length}
              questions={questions}
              disabled={blocked}
              onSend={(input) => void send(input)}
            />
          </div>
        )}
        {thinking === null && nextStep}
      </ChatLog>

      {job && (
        <>
          <JobProgress job={job} />
          <StopRun productionId={productionId} job={job} kind="producer" onChange={onTurn} />
        </>
      )}
      <TurnNotices
        fallback={conversation.source === "fallback"}
        problem={thinking === null ? problem : null}
        error={error}
      />

      <Composer
        message={message}
        placeholder={isNew ? "Tell me about the idea" : "Reply, or change anything in the brief"}
        blocked={blocked}
        onChange={setMessage}
        onSend={() => void sendTyped(message)}
      />
    </section>
  );
}

function TurnNotices({
  fallback,
  problem,
  error,
}: {
  /** No language model answered. */
  fallback: boolean;
  problem: StudioStepProblem | null;
  error: string | null;
}) {
  return (
    <>
      {fallback && (
        <SystemMessage tone="info" title="The Producer is working from a checklist">
          No language model answered, so these are the standard questions. <Link href="/settings">Add a key in Settings</Link>{" "}
          for a real conversation.
        </SystemMessage>
      )}
      {!error && problem && <StepProblem problem={problem} />}
      {error && (
        <SystemMessage tone="critical" title="The Producer did not get that">
          {error}
          <OperatorAuthErrorAction error={error} />
        </SystemMessage>
      )}
    </>
  );
}

/** The conversation, which stays at its newest line. */
function ChatLog({
  chat,
  thinking,
  children,
}: {
  chat: NonNullable<StudioProducerConversation["chat"]>;
  /** The message the Producer thinks about, or null. */
  thinking: string | null;
  children: React.ReactNode;
}) {
  const logRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const log = logRef.current;
    if (log) {
      log.scrollTop = log.scrollHeight;
    }
  }, [chat.length, thinking]);
  return (
    <div className="chat-log" role="log" aria-label="Producer conversation" tabIndex={0} ref={logRef}>
      <ProducerMessage>
        <p>{WELCOME}</p>
      </ProducerMessage>
      <ChatTranscript chat={chat} />
      {thinking !== null && (
        <>
          {thinking && <ChatTranscript chat={[{ role: "user", content: thinking }]} />}
          <ProducerMessage>
            <p className="chat-thinking">Thinking it through</p>
          </ProducerMessage>
        </>
      )}
      {children}
    </div>
  );
}

function Composer({
  message,
  placeholder,
  blocked,
  onChange,
  onSend,
}: {
  message: string;
  placeholder: string;
  blocked: boolean;
  onChange: (message: string) => void;
  onSend: () => void;
}) {
  return (
    <form
      className="chat-composer"
      onSubmit={(event) => {
        event.preventDefault();
        onSend();
      }}
    >
      <label htmlFor="producer-message" className="sr-only">
        Message to the Producer
      </label>
      <textarea
        id="producer-message"
        value={message}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            if (!blocked) {
              onSend();
            }
          }
        }}
        rows={2}
        maxLength={4000}
        placeholder={placeholder}
      />
      <button type="submit" className="primary-button" disabled={blocked || !message.trim()}>
        Send
      </button>
    </form>
  );
}
