"use client";

import { useState, useRef, useEffect } from "react";
import dynamic from 'next/dynamic';
import { createBrowserClient } from "@supabase/ssr";
import { useRouter, useSearchParams } from "next/navigation";
import { Session } from "@supabase/supabase-js";
import {
  Mic,
  Send,
  Image as ImageIcon,
  User,
  Bot,
  Plus,
  Menu,
  X,
  Copy,
  ThumbsUp,
  ThumbsDown,
  Trash2,
  Sparkles,
  MessageCircle,
  Zap,
  Globe,
  ChevronDown,
  Command,
  Loader2,
  LogOut,
  MessageSquare
} from "lucide-react";
import { fetchSessions, fetchSessionMessages, deleteSession, sendChatRequest, transcribeAudio, createSession, DBMessage, DBSession } from "@/lib/api";
import { MarkdownRenderer } from "./MarkdownRenderer"; // Import the renderer

const AudioRecorder = dynamic(() => import('./AudioRecorder'), {
  ssr: false,
  loading: () => (
    <button className="p-3 rounded-full text-slate-300 cursor-not-allowed">
      <Mic className="w-5 h-5" />
    </button>
  )
});

const parseMessageContent = (content: string) => {
  const imageRegex = /(\n|^)\[Image Source\]:\s*(https?:\/\/[^\s]+)/i;
  const audioRegex = /(\n|^)\[Audio Source\]:\s*(https?:\/\/[^\s]+)/i;

  const imageMatch = content.match(imageRegex);
  const audioMatch = content.match(audioRegex);

  const imageUrl = imageMatch ? imageMatch[2] : undefined;
  const audioUrl = audioMatch ? audioMatch[2] : undefined;

  let text = content
    .replace(imageRegex, '')
    .replace(audioRegex, '')
    .trim();

  return { text, imageUrl, audioUrl };
};

interface ChatProps {
  session: Session | null;
  guestName: string;
  isGuest: boolean;
}

type Message = {
  id: string;
  role: "user" | "ai";
  text: string;
  image?: string;
  audioUrl?: string;
  audio?: boolean;
  transcribing?: boolean;
  timestamp: Date;
  liked?: boolean;
  disliked?: boolean;
};

export default function ChatComponent({ session, guestName, isGuest }: ChatProps) {
  const supabase = createBrowserClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!
  );
  const router = useRouter();
  const searchParams = useSearchParams();

  const getAuthHeaders = () => {
    const headers: Record<string, string> = {};
    if (isGuest) {
      headers["X-Guest-Name"] = guestName;
    } else if (session?.access_token) {
      headers["Authorization"] = `Bearer ${session.access_token}`;
    }
    return headers;
  };

  const [selectedModel, setSelectedModel] = useState<string>("smollm");
  const [messages, setMessages] = useState<Message[]>([]);
  const [sessions, setSessions] = useState<DBSession[]>([]);

  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  // We use this ref to know what the user is currently LOOKING at.
  const currentSessionIdRef = useRef<string | null>(null);

  const [input, setInput] = useState("");
  const [selectedImage, setSelectedImage] = useState<File | null>(null);

  // generatingSessionId tracks which session is currently "busy" with a backend request.
  // This powers the sidebar spinner.
  const [generatingSessionId, setGeneratingSessionId] = useState<string | null>(null);

  const [streaming, setStreaming] = useState(false);
  const [showLoadingAnimation] = useState(true);

  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [connectionStatus, setConnectionStatus] = useState<"online" | "offline" | "checking">("checking");
  const [isModelMenuOpen, setIsModelMenuOpen] = useState(false);
  const [historyError, setHistoryError] = useState(false);
  const [guestWarning, setGuestWarning] = useState(false);
  const [recorderStatus, setRecorderStatus] = useState("idle");

  const [isFetchingHistory, setIsFetchingHistory] = useState(!!searchParams.get('id'));

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const selectedModelRef = useRef(selectedModel);

  // Is the CURRENTLY VIEWED chat generating?
  const isGenerating = !!generatingSessionId && generatingSessionId === currentSessionId;

  useEffect(() => {
    selectedModelRef.current = selectedModel;
  }, [selectedModel]);

  useEffect(() => {
    currentSessionIdRef.current = currentSessionId;
  }, [currentSessionId]);

  useEffect(() => {
    const init = async () => {
      if (isGuest) return;
      try {
        setHistoryError(false);
        const data = await fetchSessions(getAuthHeaders());
        setSessions(data);

        const urlSessionId = searchParams.get('id');
        if (urlSessionId) {
          const exists = data.find(s => s.id === urlSessionId);
          if (exists) {
            loadSessionMessages(urlSessionId);
          }
        }
      } catch (err) {
        console.error("Failed to load sessions:", err);
        setHistoryError(true);
      }
    };
    init();
  }, [isGuest]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadSessionMessages = async (sessionId: string) => {
    setMessages([]);
    setIsFetchingHistory(true);
    setStreaming(false);

    setCurrentSessionId(sessionId);
    // Ref updated via useEffect dependency, but we set it manually here for safety in same tick
    currentSessionIdRef.current = sessionId;

    if (!isGuest) {
      router.push(`/chat?id=${sessionId}`, { scroll: false });
    }

    try {
      const data = await fetchSessionMessages(sessionId, getAuthHeaders());

      // Guard: Only update if user hasn't switched again
      if (currentSessionIdRef.current === sessionId) {
        const formattedMessages: Message[] = data.map((msg: DBMessage) => {
          const { text, imageUrl, audioUrl } = parseMessageContent(msg.content);
          return {
            id: msg.id.toString(),
            role: msg.role === "assistant" ? "ai" : "user",
            text: text,
            image: imageUrl,
            audioUrl: audioUrl,
            timestamp: new Date(msg.created_at),
          };
        });
        setMessages(formattedMessages);
      }
      if (window.innerWidth < 768) setSidebarOpen(false);
    } catch (err) {
      console.error("Failed to load messages:", err);
    } finally {
      setIsFetchingHistory(false);
    }
  };

  const handleLogout = async () => {
    await supabase.auth.signOut();
    window.location.href = '/';
  };

  // The critical generation logic
  const performGeneration = async (promptText: string, imageFile: File | null, audioUrl: string | null, sessionId: string) => {
    // 1. Set global "busy" state for this specific session ID
    setGeneratingSessionId(sessionId);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    const aiMessageId = (Date.now() + 1).toString();

    // 2. Add placeholder ONLY if we are looking at this chat
    if (currentSessionIdRef.current === sessionId) {
      const aiPlaceholder: Message = {
        id: aiMessageId,
        role: 'ai',
        text: "",
        timestamp: new Date(),
      };
      setMessages(prev => [...prev, aiPlaceholder]);
    }

    try {
      const formData = new FormData();
      formData.append("prompt", promptText);
      formData.append("model", selectedModelRef.current);
      formData.append("session_id", sessionId);

      if (imageFile) formData.append("image", imageFile);
      if (audioUrl) formData.append("audio_url", audioUrl);

      const response = await sendChatRequest(formData, getAuthHeaders(), controller.signal);
      if (!response.body) throw new Error("No response body");

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let done = false;
      let accumulatedText = "";
      let firstChunkReceived = false;

      while (!done) {
        const { value, done: doneReading } = await reader.read();
        done = doneReading;

        if (value) {
          const chunk = decoder.decode(value, { stream: true });
          accumulatedText += chunk;

          if (!firstChunkReceived && accumulatedText.trim()) {
            firstChunkReceived = true;
            // If we are looking at this chat, show stream
            if (currentSessionIdRef.current === sessionId) {
              setStreaming(true);
            }
          }

          // CRITICAL: Only call setMessages if we are currently viewing THIS session.
          // If the user switches to Chat B, currentSessionIdRef.current will be "Chat B".
          // sessionId (from closure) is "Chat A". They won't match.
          // So we skip the update, but the loop continues draining the stream (saving to DB).
          if (currentSessionIdRef.current === sessionId) {
            setMessages(prev =>
              prev.map(msg =>
                msg.id === aiMessageId
                  ? { ...msg, text: accumulatedText }
                  : msg
              )
            );
          }
        }
      }
    } catch (error: unknown) {
      if (error instanceof Error && error.name === 'AbortError') return;

      console.error(error);
      if (currentSessionIdRef.current === sessionId) {
        setMessages(prev =>
          prev.map(msg =>
            msg.id === aiMessageId
              ? { ...msg, text: "Error. Please try again." }
              : msg
          )
        );
        setConnectionStatus('offline');
      }
    } finally {
      // Clear global busy state
      setGeneratingSessionId(prev => (prev === sessionId ? null : prev));

      if (textareaRef.current) textareaRef.current.style.height = 'auto';
      if (currentSessionIdRef.current === sessionId) {
        setStreaming(false);
      }

      abortControllerRef.current = null;

      if (!isGuest) {
        fetchSessions(getAuthHeaders()).then(setSessions);
      }
    }
  };

  const generateAIResponse = async (promptText: string, imageFile: File | null = null, audioUrl: string | null = null) => {
    let activeSessionId = currentSessionId;

    if (!activeSessionId && !isGuest) {
      try {
        const newSession = await createSession(promptText.substring(0, 30) + "...", getAuthHeaders());
        if (newSession) {
          activeSessionId = newSession.id;
          setCurrentSessionId(activeSessionId);
          currentSessionIdRef.current = activeSessionId;
          setSessions(prev => [newSession, ...prev]);
          router.push(`/chat?id=${activeSessionId}`, { scroll: false });
        }
      } catch (e) {
        console.error("Failed to create session:", e);
        return;
      }
    } else if (!activeSessionId && isGuest) {
      // Create temporary guest session
      activeSessionId = `guest-${Date.now()}`;
      setCurrentSessionId(activeSessionId);
      currentSessionIdRef.current = activeSessionId;
      
      const guestSession: DBSession = {
        id: activeSessionId,
        user_id: 'guest',
        title: promptText.substring(0, 30) + "...",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString()
      };
      
      setSessions(prev => [guestSession, ...prev]);
    }

    if (activeSessionId) {
      await performGeneration(promptText, imageFile, audioUrl, activeSessionId);
    }
  };

  const handleRecordingStop = async (blobUrl: string, blob: Blob) => {
    const newMessageId = Date.now().toString();
    const userMessage: Message = {
      id: newMessageId,
      role: 'user',
      text: "",
      audioUrl: blobUrl,
      audio: true,
      timestamp: new Date(),
      transcribing: true
    };
    setMessages(prev => [...prev, userMessage]);

    try {
      const formData = new FormData();
      formData.append("audio", blob, "recording.wav");

      const data = await transcribeAudio(formData, getAuthHeaders());

      setMessages(prev => prev.map(msg =>
        msg.id === newMessageId
          ? { ...msg, text: data.text, transcribing: false, audioUrl: data.audio_url }
          : msg
      ));

      if (data.text) {
        await generateAIResponse(data.text, null, data.audio_url);
      }

    } catch (error) {
      console.error("Transcription error:", error);
      setMessages(prev => prev.map(msg =>
        msg.id === newMessageId
          ? { ...msg, transcribing: false, text: "Error: Could not transcribe audio." }
          : msg
      ));
    }
  };

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 128)}px`;
    }
  }, [input]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isGenerating]);

  useEffect(() => {
    const checkConnection = async () => {
      try {
        setConnectionStatus("online");
      } catch {
        setConnectionStatus("offline");
      }
    };
    checkConnection();
  }, []);

  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth < 768) {
        setSidebarOpen(false);
      } else {
        setSidebarOpen(true);
      }
    };
    handleResize();
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  const stopGeneration = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
      setGeneratingSessionId(null);
      setStreaming(false);
    }
  };

  const sendMessage = async () => {
    if (!input.trim() && !selectedImage) return;

    const newMessageId = Date.now().toString();
    const userMessage: Message = {
      id: newMessageId,
      role: 'user',
      text: input,
      image: selectedImage ? URL.createObjectURL(selectedImage) : undefined,
      audio: false,
      timestamp: new Date(),
    };

    setMessages(prev => [...prev, userMessage]);

    const textToSend = input;
    const imageToSend = selectedImage;

    setInput("");
    setSelectedImage(null);

    await generateAIResponse(textToSend, imageToSend, null);
  };

  const handleNewChat = () => {
    if (isGuest) {
      setGuestWarning(true);
      setTimeout(() => setGuestWarning(false), 5000);
    }
    setMessages([]);
    setCurrentSessionId(null);
    currentSessionIdRef.current = null;
    setInput("");
    setSelectedImage(null);

    if (!isGuest) {
      router.push('/chat', { scroll: false });
    }
    if (window.innerWidth < 768) setSidebarOpen(false);
  };

  const handleDeleteSession = async (e: React.MouseEvent, sessionId: string) => {
    e.stopPropagation();
    if (!confirm("Are you sure you want to delete this chat?")) return;
    try {
      await deleteSession(sessionId, getAuthHeaders());
      setSessions(prev => prev.filter(s => s.id !== sessionId));
      if (currentSessionId === sessionId) {
        handleNewChat();
      }
    } catch (err) {
      console.error("Failed to delete session", err);
    }
  };

  const handleImageUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      setSelectedImage(file);
    }
  };

  const formatDate = (date: Date) => {
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
  };

  const handleFeedback = (messageId: string, feedback: 'like' | 'dislike') => {
    setMessages(prev =>
      prev.map(msg => {
        if (msg.id === messageId) {
          if (feedback === 'like') {
            return { ...msg, liked: !msg.liked, disliked: msg.liked ? false : msg.disliked };
          } else {
            return { ...msg, disliked: !msg.disliked, liked: msg.disliked ? false : msg.liked };
          }
        }
        return msg;
      })
    );
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!isGenerating && !(recorderStatus === "recording")) {
        sendMessage();
      }
    }
  };

  return (
    <div className="flex h-[100dvh] w-full items-center justify-center p-0 md:p-6 lg:p-8">
      {/* Glass Container */}
      <div className="relative flex h-full w-full max-w-[1400px] overflow-hidden rounded-none md:rounded-3xl border-0 md:border border-white/40 bg-white/30 shadow-none md:shadow-2xl backdrop-blur-xl ring-0 md:ring-1 ring-white/10 md:h-[90vh]">

        {/* Sidebar */}
        <div className={`fixed inset-y-0 left-0 z-50 w-[280px] h-full bg-white/90 backdrop-blur-3xl border-r border-white/20 transition-all duration-300 ease-[cubic-bezier(0.25,1,0.5,1)] md:relative md:inset-auto md:z-auto md:bg-white/40 md:backdrop-blur-xl flex flex-col ${sidebarOpen ? 'translate-x-0 md:w-80' : '-translate-x-full md:translate-x-0 md:w-0 md:overflow-hidden'}`}>
          <div className="p-4 md:p-6 flex items-center justify-between border-b border-white/10">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-tr from-violet-600 to-indigo-600 shadow-lg shadow-indigo-500/20 text-white">
                <Bot className="w-6 h-6" />
              </div>
              <h2 className="text-xl font-bold tracking-tight text-slate-800">
                LLM Chat
              </h2>
            </div>
            <button
              onClick={() => setSidebarOpen(false)}
              className="p-2 rounded-lg hover:bg-white/40 md:hidden text-slate-600 transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          <div className="p-4 relative">
            {isGuest && guestWarning && (
              <div className="absolute top-[-40px] left-4 right-4 flex items-center justify-between text-[10px] text-indigo-700 bg-indigo-50 border border-indigo-200 rounded-lg px-3 py-2 shadow-sm animate-in fade-in slide-in-from-bottom-2 z-30">
                <span>Login to save your chat history permanently.</span>
                <button onClick={() => setGuestWarning(false)} className="ml-2 hover:bg-indigo-100 p-0.5 rounded">
                  <X className="w-3 h-3" />
                </button>
              </div>
            )}
            <button
              className="group w-full flex items-center gap-3 p-4 rounded-xl bg-gradient-to-r from-violet-600 to-indigo-600 text-white shadow-lg shadow-indigo-500/25 hover:shadow-indigo-500/40 hover:scale-[1.02] transition-all duration-300"
              onClick={handleNewChat}
            >
              <Plus className="w-5 h-5 group-hover:rotate-90 transition-transform duration-300" />
              <span className="font-semibold">New Chat</span>
            </button>
          </div>

          <div className="flex-1 overflow-y-auto px-4 py-2 custom-scrollbar">
            <h3 className="text-xs font-bold text-slate-500 px-4 py-2 uppercase tracking-widest mb-2">History</h3>
            {historyError ? (
              <div className="px-4 py-3 text-xs text-red-500 bg-red-50 rounded-lg mx-2 border border-red-100">
                Failed to load history. <br /> Check connection.
              </div>
            ) : sessions.length > 0 ? (
              <div className="space-y-1">
                {sessions.map((sess) => (
                  <div
                    key={sess.id}
                    onClick={() => { loadSessionMessages(sess.id); if (window.innerWidth < 768) setSidebarOpen(false); }}
                    className={`group relative flex items-center gap-3 p-3 rounded-xl border cursor-pointer transition-all duration-200 ${currentSessionId === sess.id ? 'bg-white/60 border-white/40 shadow-sm' : 'bg-transparent border-transparent hover:bg-white/40 hover:border-white/20'}`}
                  >
                    <div className="flex items-center gap-3 flex-1 min-w-0">
                      {generatingSessionId === sess.id ? (
                        <Loader2 className="w-4 h-4 text-indigo-600 animate-spin shrink-0" />
                      ) : (
                        <MessageSquare className="w-4 h-4 text-slate-500 shrink-0" />
                      )}
                      <p className={`text-sm font-medium truncate ${currentSessionId === sess.id ? 'text-slate-800' : 'text-slate-600'}`}>
                        {sess.title || "New Chat"}
                      </p>
                    </div>
                    <button
                      onClick={(e) => handleDeleteSession(e, sess.id)}
                      className="p-1.5 rounded-lg hover:bg-red-50 text-slate-400 hover:text-red-500 transition-all"
                      title="Delete Chat"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center py-10 text-slate-400 opacity-60">
                <MessageCircle className="w-8 h-8 mb-2" />
                <span className="text-sm">No recent chats</span>
              </div>
            )}
          </div>

          <div className="p-4 border-t border-white/10 bg-white/10 backdrop-blur-sm">
            <div className="flex items-center gap-3 p-3 rounded-xl hover:bg-white/40 transition-colors cursor-pointer border border-transparent hover:border-white/20 group">
              <div className="h-10 w-10 rounded-full bg-gradient-to-br from-pink-400 to-rose-400 flex items-center justify-center shadow-sm text-white font-bold">
                {isGuest
                  ? guestName[0]?.toUpperCase()
                  : (session?.user?.user_metadata?.given_name?.[0] || session?.user?.user_metadata?.name?.[0] || session?.user?.email?.[0])?.toUpperCase()}
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-bold text-slate-800 truncate">
                  {isGuest
                    ? guestName
                    : (session?.user?.user_metadata?.given_name || session?.user?.user_metadata?.name || session?.user?.email?.split('@')[0])}
                </p>
                <p className="text-xs text-slate-500 truncate">{isGuest ? 'Guest Access' : 'Verified User'}</p>
              </div>
              <button
                onClick={handleLogout}
                className="p-1.5 rounded-lg text-slate-400 hover:bg-red-50 hover:text-red-500 transition-colors"
                title="Logout"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>

        {/* Overlay for mobile sidebar */}
        {sidebarOpen && (
          <div
            className="fixed inset-0 bg-black/40 backdrop-blur-sm z-40 md:hidden animate-in fade-in duration-200"
            onClick={() => setSidebarOpen(false)}
          />
        )}

        {/* Main Chat Area */}
        <div className="flex-1 flex flex-col h-full bg-white/20 relative w-full">

          {/* Header */}
          <header className="absolute top-0 left-0 right-0 h-16 md:h-20 px-3 md:px-6 flex items-center justify-between z-20 bg-gradient-to-b from-white/80 to-transparent backdrop-blur-[2px]">
            <div className="flex items-center gap-2 md:gap-4 min-w-0 flex-1">
              <button
                onClick={() => setSidebarOpen(true)}
                className={`p-2 rounded-xl hover:bg-white/50 text-slate-700 transition-all flex-shrink-0 ${sidebarOpen ? 'hidden md:flex' : 'flex'}`}
              >
                <Menu className="w-5 h-5" />
              </button>

              <div className="relative group flex-shrink-1 min-w-0">
                <button
                  onClick={() => setIsModelMenuOpen(!isModelMenuOpen)}
                  className="flex items-center gap-2 px-3 md:px-4 py-2 md:py-2.5 rounded-full bg-white/60 hover:bg-white/80 border border-white/60 shadow-sm hover:shadow-md transition-all duration-300 cursor-pointer max-w-full"
                >
                  <div className={`w-2 h-2 rounded-full flex-shrink-0 ${connectionStatus === 'online' ? 'bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.4)]' : 'bg-amber-500 animate-pulse'}`} />
                  <span className="font-semibold text-xs md:text-sm tracking-wide text-slate-700 truncate block">
                    {selectedModel === 'smollm' ? 'SmolLM2' : 'Gemma 3'} <span className="hidden sm:inline opacity-75">({selectedModel === 'smollm' ? 'Multimodal' : 'Text Only'})</span>
                  </span>
                  <ChevronDown className={`w-3.5 h-3.5 md:w-4 md:h-4 text-slate-500 transition-transform duration-300 flex-shrink-0 ${isModelMenuOpen ? 'rotate-180' : ''}`} />
                </button>
                {isModelMenuOpen && (
                  <div className="absolute top-full left-0 mt-2 w-64 p-1 rounded-2xl bg-white/80 backdrop-blur-xl border border-white/50 shadow-xl origin-top-left animate-in fade-in zoom-in-95 duration-200 z-50">
                    <button onClick={() => { setSelectedModel('smollm'); setIsModelMenuOpen(false); }} className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-sm font-medium transition-colors ${selectedModel === 'smollm' ? 'bg-indigo-50 text-indigo-700' : 'text-slate-600 hover:bg-white/50'}`}>SmolLM2 (135M){selectedModel === 'smollm' && <div className="w-1.5 h-1.5 rounded-full bg-indigo-600" />}</button>
                    <button onClick={() => { setSelectedModel('gemma'); setSelectedImage(null); setIsModelMenuOpen(false); }} className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-sm font-medium transition-colors ${selectedModel === 'gemma' ? 'bg-indigo-50 text-indigo-700' : 'text-slate-600 hover:bg-white/50'}`}>Gemma 3 (270M){selectedModel === 'gemma' && <div className="w-1.5 h-1.5 rounded-full bg-indigo-600" />}</button>
                  </div>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2"></div>
          </header>

          {/* Messages Area */}
          <div className="flex-1 overflow-y-auto pt-20 md:pt-24 pb-28 md:pb-32 px-4 md:px-8 scroll-smooth no-scrollbar">
            {messages.length === 0 && !isFetchingHistory && !isGenerating ? (
              <div className="h-full flex flex-col items-center justify-center text-center p-4 animate-in fade-in duration-700">
                <div className="mb-6 md:mb-8 relative">
                  <div className="absolute inset-0 bg-violet-500/20 blur-3xl rounded-full"></div>
                  <div className="relative p-5 md:p-6 bg-white/60 rounded-[2rem] shadow-xl border border-white/50 backdrop-blur-md">
                    <Sparkles className="w-10 h-10 md:w-12 md:h-12 text-violet-600" />
                  </div>
                </div>

                <h2 className="text-3xl md:text-4xl font-bold mb-4 bg-gradient-to-r from-violet-600 to-indigo-600 bg-clip-text text-transparent">
                  Hello, {isGuest ? "Guest" : (session?.user?.user_metadata?.given_name || "there")}!
                </h2>
                <p className="text-slate-600 mb-8 md:mb-10 text-base md:text-lg max-w-md leading-relaxed">
                  I&apos;m your personal AI assistant running on <strong>{selectedModel === 'smollm' ? 'SmolLM2' : 'Gemma 3-270M'}</strong>.
                  How can I help you be productive today?
                </p>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 md:gap-4 w-full max-w-3xl">
                  {[
                    { icon: MessageCircle, title: "Draft an email", desc: "Write a professional email" },
                    { icon: Zap, title: "Explain a concept", desc: "Quantum computing simplified" },
                    { icon: Globe, title: "Generate ideas", desc: "Startup business brainstorm" },
                    { icon: Command, title: "Code assistance", desc: "React component help" },
                  ].map((item, idx) => (
                    <button
                      key={idx}
                      onClick={() => setInput(item.desc)}
                      className="group flex flex-col items-start p-4 md:p-5 rounded-2xl bg-white/40 hover:bg-white/70 border border-white/40 hover:border-white/60 shadow-sm hover:shadow-md transition-all duration-300 text-left"
                    >
                      <div className="flex items-center gap-3 mb-2">
                        <div className="p-2 rounded-lg bg-indigo-50/50 text-indigo-600 group-hover:scale-110 transition-transform">
                          <item.icon className="w-5 h-5" />
                        </div>
                        <h3 className="font-semibold text-slate-800 text-sm md:text-base">{item.title}</h3>
                      </div>
                      <p className="text-xs md:text-sm text-slate-500 pl-1">{item.desc}</p>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="max-w-4xl mx-auto w-full space-y-6 md:space-y-8">
                {isFetchingHistory && messages.length === 0 ? (
                  <div className="flex h-full flex-col items-center justify-center pt-20 text-slate-400">
                    <Loader2 className="w-8 h-8 animate-spin mb-4 text-indigo-500" />
                    <p>Loading chat history...</p>
                  </div>
                ) : (
                  <>
                    {messages.map((msg) => {
                      if (msg.role === "ai" && !msg.text && !msg.image && !msg.audioUrl) return null;

                      return (
                        <div
                          key={msg.id}
                          className={`flex gap-3 md:gap-4 ${msg.role === "user" ? "flex-row-reverse" : "flex-row"}`}
                        >
                          <div className={`flex-shrink-0 w-8 h-8 md:w-10 md:h-10 rounded-full flex items-center justify-center shadow-md ${msg.role === "user"
                            ? "bg-gradient-to-br from-violet-600 to-indigo-600 text-white"
                            : "bg-white text-violet-600 border border-violet-100"
                            }`}>
                            {msg.role === "user" ? <User className="w-4 h-4 md:w-5 md:h-5" /> : <Bot className="w-5 h-5 md:w-6 md:h-6" />}
                          </div>

                          <div className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"} max-w-[90%] md:max-w-[75%]`}>
                            <div className={`p-4 md:p-5 rounded-2xl shadow-sm backdrop-blur-sm ${msg.role === "user"
                              ? "bg-gradient-to-br from-violet-600 to-indigo-600 text-white rounded-tr-sm"
                              : "bg-white/70 border border-white/50 text-slate-800 rounded-tl-sm"
                              }`}>
                              {msg.image && (
                                <div className="relative mb-3 rounded-2xl overflow-hidden border border-white/10 bg-black/20 shadow-sm transition-all hover:border-white/20">
                                  <img
                                    src={msg.image}
                                    alt="User upload"
                                    className="max-h-64 w-auto object-contain block"
                                  />
                                </div>
                              )}

                              {msg.audioUrl && (
                                <div className={`mb-2 w-full md:w-64 ${msg.text ? 'border-b border-white/20 pb-2' : ''}`}>
                                  <audio controls src={msg.audioUrl} className="w-full h-10 rounded" />
                                </div>
                              )}

                              {msg.transcribing ? (
                                <div className="flex items-center gap-2 text-sm italic opacity-80 mt-2">
                                  <Loader2 className="w-4 h-4 animate-spin" />
                                  <span>Transcribing...</span>
                                </div>
                              ) : (
                                msg.text && (
                                  <div className={`leading-relaxed text-sm md:text-[15px] ${msg.role === 'user' ? 'text-indigo-50 whitespace-pre-wrap break-words' : 'text-slate-700'}`}>
                                    {msg.role === 'ai' ? (
                                      <MarkdownRenderer content={msg.text} />
                                    ) : (
                                      msg.text
                                    )}
                                  </div>
                                )
                              )}
                            </div>

                            <div className="flex items-center gap-3 mt-2 px-1 opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-opacity">
                              <span className="text-[10px] md:text-xs font-medium text-slate-400">{formatDate(msg.timestamp)}</span>
                              {msg.role === "ai" && (
                                <div className="flex items-center gap-1">
                                  <button
                                    onClick={() => handleFeedback(msg.id, 'like')}
                                    className={`p-1.5 rounded-full hover:bg-white/50 transition-colors ${msg.liked ? 'text-green-500 bg-green-50/50' : 'text-slate-400'}`}
                                  >
                                    <ThumbsUp className="w-3.5 h-3.5" />
                                  </button>
                                  <button
                                    onClick={() => handleFeedback(msg.id, 'dislike')}
                                    className={`p-1.5 rounded-full hover:bg-white/50 transition-colors ${msg.disliked ? 'text-red-500 bg-red-50/50' : 'text-slate-400'}`}
                                  >
                                    <ThumbsDown className="w-3.5 h-3.5" />
                                  </button>
                                  <button
                                    onClick={() => copyToClipboard(msg.text)}
                                    className="p-1.5 rounded-full hover:bg-white/50 text-slate-400 transition-colors"
                                  >
                                    <Copy className="w-3.5 h-3.5" />
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}

                    {isGenerating && showLoadingAnimation && messages.length > 0 && (
                      <div className="flex gap-4">
                        <div className="flex-shrink-0 w-8 h-8 md:w-10 md:h-10 rounded-full bg-white text-violet-600 border border-violet-100 flex items-center justify-center shadow-md">
                          <Bot className="w-5 h-5 md:w-6 md:h-6" />
                        </div>
                        <div className="p-4 md:p-6 rounded-2xl rounded-tl-sm bg-white/70 border border-white/50 shadow-sm backdrop-blur-sm">
                          <div className="flex space-x-2">
                            <div className="w-2.5 h-2.5 rounded-full bg-violet-400/60 animate-bounce"></div>
                            <div className="w-2.5 h-2.5 rounded-full bg-violet-400/60 animate-bounce" style={{ animationDelay: '0.15s' }}></div>
                            <div className="w-2.5 h-2.5 rounded-full bg-violet-400/60 animate-bounce" style={{ animationDelay: '0.3s' }}></div>
                          </div>
                        </div>
                      </div>
                    )}
                  </>
                )}

                <div ref={messagesEndRef} className="h-4" />
              </div>
            )}
          </div>

          {/* Input Area */}
          <div className="absolute bottom-0 left-0 right-0 p-4 md:p-6 bg-gradient-to-t from-white/80 via-white/60 to-transparent z-20">
            {selectedImage && (
              <div className="absolute bottom-full left-4 md:left-6 mb-2 flex items-center justify-between bg-white/80 backdrop-blur-md p-2 md:p-3 pr-4 rounded-xl shadow-lg border border-white/50 animate-in slide-in-from-bottom-2">
                <div className="flex items-center gap-3">
                  <div className="h-8 w-8 md:h-10 md:w-10 bg-indigo-50 rounded-lg flex items-center justify-center text-indigo-600">
                    <ImageIcon className="w-4 h-4 md:w-5 md:h-5" />
                  </div>
                  <div>
                    <p className="text-[10px] font-bold text-slate-500 uppercase">Attached</p>
                    <p className="text-xs md:text-sm font-medium text-slate-800 truncate max-w-[120px] md:max-w-[150px]">{selectedImage.name}</p>
                  </div>
                </div>
                <button
                  onClick={() => setSelectedImage(null)}
                  className="ml-4 p-1 rounded-full hover:bg-red-50 text-slate-400 hover:text-red-500 transition-colors"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            )}

            <div className="max-w-4xl mx-auto relative">
              <div className={`relative flex items-end gap-2 p-2 rounded-[1.5rem] bg-white/70 backdrop-blur-xl border border-white/50 shadow-[0_8px_32px_rgba(31,38,135,0.07)] transition-shadow duration-300 ${input || selectedImage ? 'shadow-xl ring-1 ring-indigo-500/20' : ''}`}>

                <div className="flex gap-1 mb-1 flex-shrink-0">
                  {selectedModel !== 'gemma' ? (
                    <>
                      <button
                        onClick={() => fileInputRef.current?.click()}
                        className="p-2 md:p-3 rounded-full hover:bg-indigo-50 text-slate-500 hover:text-indigo-600 transition-all active:scale-95"
                        disabled={isGenerating || streaming || recorderStatus === "recording"}
                        title="Upload image"
                      >
                        <ImageIcon className="w-5 h-5" />
                      </button>
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept="image/*"
                        className="hidden"
                        onChange={handleImageUpload}
                      />
                    </>
                  ) : (
                    <div
                      className="p-2 md:p-3 rounded-full text-slate-300 cursor-not-allowed"
                      title="Images not supported with Gemma (text-only model)"
                    >
                      <ImageIcon className="w-5 h-5" />
                    </div>
                  )}

                  <AudioRecorder
                    onStop={handleRecordingStop}
                    disabled={isGenerating || streaming || recorderStatus === "recording"}
                    onStatusChange={setRecorderStatus}
                  />
                </div>

                <textarea
                  ref={textareaRef}
                  className="w-full max-h-32 py-2.5 md:py-3.5 px-2 bg-transparent border-0 focus:ring-0 focus:outline-none placeholder:text-slate-400 text-slate-700 resize-none font-medium leading-relaxed custom-scrollbar text-sm md:text-base"
                  placeholder="Ask me anything..."
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleKeyDown}
                  disabled={isGenerating || streaming || recorderStatus === "recording"}
                  rows={1}
                />

                {isGenerating || streaming ? (
                  <button
                    onClick={stopGeneration}
                    className="mb-1 p-2 md:p-3 rounded-full bg-red-50 text-red-500 hover:bg-red-100 transition-all duration-300 shadow-lg active:scale-95 flex-shrink-0"
                    title="Stop generating"
                  >
                    <div className="w-5 h-5 flex items-center justify-center">
                      <div className="w-3 h-3 bg-current rounded-sm" />
                    </div>
                  </button>
                ) : (
                  <button
                    onClick={() => sendMessage()}
                    disabled={recorderStatus === "recording" || (!input.trim() && !selectedImage)}
                    className={`mb-1 p-2 md:p-3 rounded-full transition-all duration-300 shadow-lg flex-shrink-0 ${input.trim() || selectedImage
                      ? "bg-gradient-to-tr from-violet-600 to-indigo-600 text-white hover:shadow-indigo-500/30 hover:scale-105 active:scale-95"
                      : "bg-slate-200 text-slate-400 cursor-not-allowed"
                      }`}
                  >
                    <Send className={`w-5 h-5 ${input.trim() || selectedImage ? 'ml-0.5' : ''}`} />
                  </button>
                )}
              </div>

              <div className="absolute -bottom-6 left-0 right-0 text-center">
                <p className="text-[9px] md:text-[10px] font-medium text-slate-400">
                  AI can make mistakes. Verify important info.
                </p>
              </div>
            </div>
          </div>

        </div>
      </div>
    </div>
  );
}