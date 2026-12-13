import { useCallback, useEffect, useRef, useState } from "react";
import { ActiveAnalysis, ApiError, ChatResponse, api } from "./api";

// Genuine local transcripts only. The server owns analytical session state and may expire it.

export interface TurnError {
  kind: "network" | "expired" | "conflict" | "unavailable" | "invalid" | "interrupted";
  message: string;
}

export interface Turn {
  type: "turn";
  id: string;
  question: string;
  scenario?: string;
  createdAt: number;
  pending: boolean;
  response?: ChatResponse;
  error?: TurnError;
  roundTripMs?: number;
}

export interface Notice {
  type: "notice";
  id: string;
  kind: "reset" | "new_session";
  createdAt: number;
}

export type Entry = Turn | Notice;

export interface Conversation {
  id: string;
  sessionId: string | null;
  title: string;
  createdAt: number;
  updatedAt: number;
  providerMode: string;
  entries: Entry[];
  activeAnalysis: ActiveAnalysis | null;
}

const STORAGE_KEY = "infera.conversations.v1";
const MAX_CONVERSATIONS = 25;

const uid = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`);

function load(): Conversation[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]") as Conversation[];
    if (!Array.isArray(parsed)) return [];
    // A turn still pending at load time never completed in this page.
    return parsed.map((c) => ({
      ...c,
      entries: c.entries.map((e) =>
        e.type === "turn" && e.pending
          ? { ...e, pending: false, error: { kind: "interrupted", message: "The page was closed before this answer arrived." } }
          : e,
      ),
    }));
  } catch {
    return [];
  }
}

function classify(error: unknown): TurnError {
  if (error instanceof ApiError) {
    if (error.status === 404)
      return {
        kind: "expired",
        message:
          "The server session for this conversation expired or the service restarted. The transcript is kept, but the analysis context is gone; the next question starts a fresh session.",
      };
    if (error.status === 409)
      return { kind: "conflict", message: "This action needs an active analysis. Run a recommendation first." };
    if (error.status === 422) return { kind: "invalid", message: "The request was rejected as invalid." };
    if (error.status === 503) return { kind: "unavailable", message: `The service is unavailable: ${error.message}.` };
    if (error.status === 0) return { kind: "network", message: error.message };
    return { kind: "unavailable", message: `Request failed (${error.status}).` };
  }
  return { kind: "network", message: "The request failed unexpectedly." };
}

export function useConversations(providerMode: string | null) {
  const [conversations, setConversations] = useState<Conversation[]>(load);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const inFlight = useRef(new Set<string>());

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(conversations.slice(0, MAX_CONVERSATIONS)));
    } catch {
      /* storage full or disabled: the in-memory transcript still works */
    }
  }, [conversations]);

  const current = conversations.find((c) => c.id === currentId) ?? null;

  const update = useCallback((id: string, fn: (c: Conversation) => Conversation) => {
    setConversations((all) => all.map((c) => (c.id === id ? fn(c) : c)));
  }, []);

  const send = useCallback(
    async (question: string, scenario?: string, retryOf?: string) => {
      if (!providerMode) return;
      let conversation = conversations.find((c) => c.id === currentId);
      if (!conversation) {
        conversation = {
          id: uid(), sessionId: null, title: question.replace(/\s+/g, " ").trim().slice(0, 80), createdAt: Date.now(), updatedAt: Date.now(),
          providerMode, entries: [], activeAnalysis: null,
        };
        const created = conversation;
        setConversations((all) => [created, ...all]);
        setCurrentId(created.id);
      }
      const id = conversation.id;
      if (inFlight.current.has(id)) return;
      inFlight.current.add(id);
      const turn: Turn = { type: "turn", id: uid(), question, scenario, createdAt: Date.now(), pending: true };
      update(id, (c) => ({
        ...c,
        updatedAt: Date.now(),
        entries: [...c.entries.filter((e) => e.id !== retryOf), turn],
      }));
      const started = performance.now();
      try {
        const response = await api.chat({ question, session_id: conversation.sessionId, scenario });
        const elapsed = performance.now() - started;
        update(id, (c) => ({
          ...c,
          sessionId: response.session_id,
          activeAnalysis: response.active_analysis,
          updatedAt: Date.now(),
          entries: c.entries.map((e) => (e.id === turn.id ? { ...turn, pending: false, response, roundTripMs: elapsed } : e)),
        }));
      } catch (error) {
        const failure = classify(error);
        update(id, (c) => {
          const expired = failure.kind === "expired";
          const entries = c.entries.map((e) => (e.id === turn.id ? { ...turn, pending: false, error: failure } : e));
          return {
            ...c,
            updatedAt: Date.now(),
            // An expired server session is replaced on the next send; the transcript is never discarded.
            sessionId: expired ? null : c.sessionId,
            activeAnalysis: expired ? null : c.activeAnalysis,
            entries: expired
              ? [...entries, { type: "notice", id: uid(), kind: "new_session", createdAt: Date.now() } as Notice]
              : entries,
          };
        });
      } finally {
        inFlight.current.delete(id);
      }
    },
    [conversations, currentId, providerMode, update],
  );

  const resetAnalysis = useCallback(async (): Promise<string | null> => {
    const conversation = conversations.find((c) => c.id === currentId);
    if (!conversation?.sessionId) return null;
    try {
      await api.reset(conversation.sessionId);
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) return "The analysis could not be reset. Try again.";
    }
    update(conversation.id, (c) => ({
      ...c,
      activeAnalysis: null,
      entries: [...c.entries, { type: "notice", id: uid(), kind: "reset", createdAt: Date.now() }],
    }));
    return null;
  }, [conversations, currentId, update]);

  const remove = useCallback(
    (id: string) => {
      setConversations((all) => all.filter((c) => c.id !== id));
      if (id === currentId) setCurrentId(null);
    },
    [currentId],
  );

  return {
    conversations,
    current,
    pending: current ? current.entries.some((e) => e.type === "turn" && e.pending) : false,
    select: setCurrentId,
    startNew: () => setCurrentId(null),
    send,
    resetAnalysis,
    remove,
  };
}
