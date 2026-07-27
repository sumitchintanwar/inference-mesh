import { createBrowserClient } from "@supabase/ssr";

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

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8080";

const getSupabaseClient = () => {
  return createBrowserClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!
  );
};

export const createSession = async (title: string, headers: Record<string, string>): Promise<DBSession | null> => {
  const supabase = getSupabaseClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user) return null;

  const { data, error } = await supabase
    .from("chat_sessions")
    .insert({ user_id: user.id, title })
    .select()
    .single();

  if (error) throw new Error(error.message);
  return data;
};

export const fetchSessions = async (headers: Record<string, string>): Promise<DBSession[]> => {
  const supabase = getSupabaseClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user) return [];

  const { data, error } = await supabase
    .from("chat_sessions")
    .select("*")
    .eq("user_id", user.id)
    .order("updated_at", { ascending: false });

  if (error) throw new Error(error.message);
  return data || [];
};

export const fetchSessionMessages = async (sessionId: string, headers: Record<string, string>): Promise<DBMessage[]> => {
  const supabase = getSupabaseClient();
  const { data, error } = await supabase
    .from("chat_messages")
    .select("*")
    .eq("session_id", sessionId)
    .order("created_at", { ascending: true });

  if (error) throw new Error(error.message);
  return data || [];
};

export const deleteSession = async (sessionId: string, headers: Record<string, string>): Promise<void> => {
  const supabase = getSupabaseClient();
  const { error } = await supabase
    .from("chat_sessions")
    .delete()
    .eq("id", sessionId);

  if (error) throw new Error(error.message);
};

export const sendChatRequest = async (
  formData: FormData,
  headers: Record<string, string>,
  signal: AbortSignal
): Promise<Response> => {
  const model = formData.get("model") as string;
  const prompt = formData.get("prompt") as string;

  const response = await fetch('/api/chat', {
    method: "POST",
    headers: {
      ...headers,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ model, prompt }),
    signal,
  });

  if (!response.body) {
    throw new Error("No response body");
  }

  return response;
};

export const transcribeAudio = async (
  formData: FormData,
  headers: Record<string, string>
): Promise<{ text: string, audio_url?: string }> => {
  throw new Error("Audio transcription is currently unsupported by the Go backend.");
};