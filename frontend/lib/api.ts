export interface DBMessage {
  id: number;
  role: string;
  content: string;
  created_at: string;
  session_id: string;
}

export interface DBSession {
  id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface TranscriptionResponse {
  text: string;
  audio_url?: string;
}

// Debugging: Log the environment variable to see what Vercel is actually injecting
console.log("Environment API URL:", process.env.NEXT_PUBLIC_API_BASE_URL);

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

export const createSession = async (title: string, headers: Record<string, string>): Promise<DBSession | null> => {
  const res = await fetch(`${API_BASE_URL}/sessions`, {
    method: "POST",
    headers: {
      ...headers,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ title }),
  });
  
  if (!res.ok) {
    throw new Error(`Failed to create session: ${res.statusText}`);
  }
  
  return res.json();
};

export const fetchSessions = async (headers: Record<string, string>): Promise<DBSession[]> => {
  const res = await fetch(`${API_BASE_URL}/sessions`, {
    headers,
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch sessions: ${res.statusText}`);
  }
  return res.json();
};

export const fetchSessionMessages = async (sessionId: string, headers: Record<string, string>): Promise<DBMessage[]> => {
  const res = await fetch(`${API_BASE_URL}/sessions/${sessionId}/messages`, {
    headers,
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch messages: ${res.statusText}`);
  }
  return res.json();
};

export const deleteSession = async (sessionId: string, headers: Record<string, string>): Promise<void> => {
  const res = await fetch(`${API_BASE_URL}/sessions/${sessionId}`, {
    method: "DELETE",
    headers,
  });
  if (!res.ok) {
    throw new Error(`Failed to delete session: ${res.statusText}`);
  }
};

export const transcribeAudio = async (
  formData: FormData,
  headers: Record<string, string>
): Promise<TranscriptionResponse> => {
  const response = await fetch(`${API_BASE_URL}/transcribe`, {
    method: "POST",
    headers,
    body: formData,
  });

  if (!response.ok) {
    throw new Error("Transcription failed");
  }

  return response.json();
};

export const sendChatRequest = async (
  formData: FormData,
  headers: Record<string, string>,
  signal: AbortSignal
): Promise<Response> => {
  const response = await fetch(`${API_BASE_URL}/chat`, {
    method: "POST",
    headers,
    body: formData,
    signal,
  });

  if (!response.body) {
    throw new Error("No response body");
  }

  return response;
};