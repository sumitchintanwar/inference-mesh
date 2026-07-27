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
  MessageCircle,
  Zap,
  Globe,
  ChevronDown,
  Command,
  Loader2,
  LogOut,
  MessageSquare,
  Box,
  Moon,
  Sun,
  Home
} from "lucide-react";
import { fetchSessions, fetchSessionMessages, deleteSession, sendChatRequest, transcribeAudio, createSession, DBMessage, DBSession } from "@/lib/api";
import { MarkdownRenderer } from "./MarkdownRenderer"; 

const AudioRecorder = dynamic(() => import('./AudioRecorder'), {
  ssr: false,
  loading: () => (
    <button className="p-2 rounded-full text-gray-300 cursor-not-allowed">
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

  const text = content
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

  const [selectedModel, setSelectedModel] = useState<string>("model-3");
  const [messages, setMessages] = useState<Message[]>([]);
  const [sessions, setSessions] = useState<DBSession[]>([]);

  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const currentSessionIdRef = useRef<string | null>(null);

  const [input, setInput] = useState("");
  const [selectedImage, setSelectedImage] = useState<File | null>(null);

  const [generatingSessionId, setGeneratingSessionId] = useState<string | null>(null);

  const [streaming, setStreaming] = useState(false);

  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [isModelMenuOpen, setIsModelMenuOpen] = useState(false);
  const [historyError, setHistoryError] = useState(false);
  const [guestWarning, setGuestWarning] = useState(false);
  const [recorderStatus, setRecorderStatus] = useState("idle");

  const [isFetchingHistory, setIsFetchingHistory] = useState(!!searchParams.get('id'));
  const [theme, setTheme] = useState<'light' | 'dark'>('light');

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const selectedModelRef = useRef(selectedModel);

  const [metrics, setMetrics] = useState<{ ttft: number | null, tokensPerSec: number | null }>({ ttft: null, tokensPerSec: null });
  const tokensCountRef = useRef(0);
  const startTimeRef = useRef<number | null>(null);
  const firstTokenTimeRef = useRef<number | null>(null);
  const metricsIntervalRef = useRef<NodeJS.Timeout | null>(null);

  const isGenerating = !!generatingSessionId && generatingSessionId === currentSessionId;

  useEffect(() => {
    selectedModelRef.current = selectedModel;
  }, [selectedModel]);

  useEffect(() => {
    currentSessionIdRef.current = currentSessionId;
  }, [currentSessionId]);

  useEffect(() => {
    const isDark = document.documentElement.classList.contains('dark');
    setTheme(isDark ? 'dark' : 'light');
  }, []);

  const guestMessagesCacheRef = useRef<Record<string, Message[]>>({});

  useEffect(() => {
    if (currentSessionId && (currentSessionId.startsWith('guest-') || isGuest)) {
      guestMessagesCacheRef.current[currentSessionId] = messages;
    }
  }, [messages, currentSessionId, isGuest]);

  const toggleTheme = () => {
    const newTheme = theme === 'light' ? 'dark' : 'light';
    setTheme(newTheme);
    if (newTheme === 'dark') {
      document.documentElement.classList.add('dark');
      localStorage.setItem('theme', 'dark');
    } else {
      document.documentElement.classList.remove('dark');
      localStorage.setItem('theme', 'light');
    }
  };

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
  }, [isGuest]); 

  async function loadSessionMessages(sessionId: string) {
    setMessages([]);
    setIsFetchingHistory(true);
    setStreaming(false);

    setCurrentSessionId(sessionId);
    currentSessionIdRef.current = sessionId;

    if (!isGuest) {
      router.push(`/chat?id=${sessionId}`, { scroll: false });
    }

    try {
      if (sessionId.startsWith('guest-') || isGuest) {
        if (currentSessionIdRef.current === sessionId) {
          const cachedMessages = guestMessagesCacheRef.current[sessionId] || [];
          setMessages(cachedMessages);
        }
      } else {
        const data = await fetchSessionMessages(sessionId, getAuthHeaders());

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

  const performGeneration = async (promptText: string, imageFile: File | null, audioUrl: string | null, sessionId: string) => {
    setGeneratingSessionId(sessionId);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    const aiMessageId = (Date.now() + 1).toString();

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
      if (!isGuest) {
        await supabase.from("chat_messages").insert({
          session_id: sessionId,
          role: "user",
          content: promptText
        });
      }

      const formData = new FormData();
      formData.append("prompt", promptText);
      formData.append("model", selectedModelRef.current);
      formData.append("session_id", sessionId);

      if (imageFile) formData.append("image", imageFile);
      if (audioUrl) formData.append("audio_url", audioUrl);

      setMetrics({ ttft: null, tokensPerSec: null });
      tokensCountRef.current = 0;
      startTimeRef.current = Date.now();
      firstTokenTimeRef.current = null;

      const response = await sendChatRequest(formData, getAuthHeaders(), controller.signal);
      if (!response.body) throw new Error("No response body");
      
      if (metricsIntervalRef.current) clearInterval(metricsIntervalRef.current);
      metricsIntervalRef.current = setInterval(() => {
        if (firstTokenTimeRef.current && tokensCountRef.current > 0) {
          const elapsedSec = (Date.now() - firstTokenTimeRef.current) / 1000;
          if (elapsedSec > 0) {
             setMetrics(m => ({ ...m, tokensPerSec: tokensCountRef.current / elapsedSec }));
          }
        }
      }, 100);

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let done = false;
      let accumulatedText = "";
      let firstChunkReceived = false;

      let buffer = "";

      while (!done) {
        const { value, done: doneReading } = await reader.read();
        done = doneReading;

        if (value) {
          buffer += decoder.decode(value, { stream: true });
          
          const parts = buffer.split('\n\n');
          buffer = parts.pop() || "";
          
          for (const part of parts) {
            if (part.startsWith("data: ")) {
              const content = part.slice(6);
              if (content.startsWith('{"error"')) {
                throw new Error(content);
              }
              try {
                const parsed = JSON.parse(content);
                if (parsed.text !== undefined) {
                  accumulatedText += parsed.text;
                } else {
                  accumulatedText += content;
                }
                tokensCountRef.current++;
              } catch (e) {
                accumulatedText += content; 
                tokensCountRef.current++;
              }
            }
          }

          if (!firstChunkReceived && accumulatedText.trim()) {
            firstChunkReceived = true;
            if (!firstTokenTimeRef.current) {
               firstTokenTimeRef.current = Date.now();
               setMetrics(m => ({ ...m, ttft: firstTokenTimeRef.current! - startTimeRef.current! }));
            }
            if (currentSessionIdRef.current === sessionId) {
              setStreaming(true);
            }
          }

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

      if (!isGuest && accumulatedText) {
        await supabase.from("chat_messages").insert({
          session_id: sessionId,
          role: "assistant",
          content: accumulatedText
        });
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
      }
    } finally {
      if (metricsIntervalRef.current) clearInterval(metricsIntervalRef.current);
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
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`;
    }
  }, [input]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isGenerating]);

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
      if (!sessionId.startsWith('guest-') && !isGuest) {
        await deleteSession(sessionId, getAuthHeaders());
      } else {
        // Just remove from in-memory cache for guest sessions
        delete guestMessagesCacheRef.current[sessionId];
      }
      setSessions(prev => prev.filter(s => s.id !== sessionId));
      if (currentSessionId === sessionId) {
        handleNewChat();
      }
    } catch (err) {
      console.error("Failed to delete session", err);
    }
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
    <div className="flex h-[100dvh] w-full bg-white dark:bg-[#0a0a0a] text-gray-900 dark:text-gray-100 overflow-hidden font-sans transition-colors duration-200">
      
      {/* Sidebar */}
      <div className={`fixed inset-y-0 left-0 z-50 flex flex-col h-full bg-gray-50 dark:bg-[#111] transition-all duration-300 ease-in-out md:relative ${sidebarOpen ? 'w-[260px] translate-x-0' : 'w-0 -translate-x-full md:translate-x-0 overflow-hidden'}`}>
        
        {/* Top Buttons */}
        <div className="p-3 flex flex-col gap-1">
          <button
            className="flex w-full items-center gap-2 p-2 rounded-md hover:bg-gray-200 dark:hover:bg-[#2f2f2f] transition-colors text-sm font-medium"
            onClick={handleNewChat}
          >
            <div className="w-6 h-6 flex items-center justify-center">
               <Box className="w-4 h-4" />
            </div>
            <span>New Chat</span>
            <div className="ml-auto">
              <Plus className="w-4 h-4" />
            </div>
          </button>
          <button
            className="flex w-full items-center gap-2 p-2 rounded-md hover:bg-gray-200 dark:hover:bg-[#2f2f2f] transition-colors text-sm font-medium text-gray-600 dark:text-gray-300"
            onClick={() => router.push('/')}
          >
            <div className="w-6 h-6 flex items-center justify-center">
               <Home className="w-4 h-4" />
            </div>
            <span>Back to Main Page</span>
          </button>
        </div>

        {/* Guest Warning */}
        {isGuest && guestWarning && (
          <div className="mx-3 mb-2 p-2 text-xs rounded bg-gray-200 dark:bg-[#2f2f2f] flex items-center justify-between">
            <span>Login to save history.</span>
            <button onClick={() => setGuestWarning(false)}><X className="w-3 h-3" /></button>
          </div>
        )}

        {/* History List */}
        <div className="flex-1 overflow-y-auto px-3 py-2 custom-scrollbar">
          <h3 className="text-xs font-semibold text-gray-500 dark:text-gray-400 px-2 py-2 mb-1">History</h3>
          {historyError ? (
            <div className="px-2 py-2 text-xs text-red-500">Failed to load history.</div>
          ) : sessions.length > 0 ? (
            <div className="space-y-1">
              {sessions.map((sess) => (
                <div
                  key={sess.id}
                  onClick={() => { loadSessionMessages(sess.id); if (window.innerWidth < 768) setSidebarOpen(false); }}
                  className={`group relative flex items-center gap-2 p-2 rounded-md cursor-pointer transition-colors text-sm ${currentSessionId === sess.id ? 'bg-gray-200 dark:bg-[#2f2f2f] font-medium' : 'hover:bg-gray-200 dark:hover:bg-[#2f2f2f]'}`}
                >
                  <MessageSquare className="w-4 h-4 text-gray-400 shrink-0" />
                  <p className="truncate flex-1">
                    {sess.title || "New Chat"}
                  </p>
                  <button
                    onClick={(e) => handleDeleteSession(e, sess.id)}
                    className="opacity-0 group-hover:opacity-100 p-1 rounded hover:bg-gray-300 dark:hover:bg-gray-600 transition-all text-gray-500 hover:text-red-500"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          ) : (
             <div className="px-2 py-2 text-xs text-gray-400">No recent chats</div>
          )}
        </div>

        {/* User Profile / Settings Bottom Bar */}
        <div className="p-3 border-t border-gray-200 dark:border-white/10 flex flex-col gap-1">
          <button
            onClick={toggleTheme}
            className="flex items-center gap-3 p-2 rounded-md hover:bg-gray-200 dark:hover:bg-[#2f2f2f] transition-colors cursor-pointer text-sm font-medium w-full"
          >
            <div className="w-5 h-5 flex items-center justify-center text-gray-500">
               {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </div>
            <span>{theme === 'dark' ? 'Light Mode' : 'Dark Mode'}</span>
          </button>

          <div className="flex items-center gap-3 p-2 rounded-md hover:bg-gray-200 dark:hover:bg-[#2f2f2f] transition-colors cursor-pointer group">
            <div className="h-7 w-7 rounded bg-gray-800 dark:bg-white text-white dark:text-black flex items-center justify-center text-xs font-bold shrink-0">
              {isGuest
                ? guestName[0]?.toUpperCase()
                : (session?.user?.user_metadata?.given_name?.[0] || session?.user?.user_metadata?.name?.[0] || session?.user?.email?.[0])?.toUpperCase()}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium truncate">
                {isGuest
                  ? guestName
                  : (session?.user?.user_metadata?.given_name || session?.user?.user_metadata?.name || session?.user?.email?.split('@')[0])}
              </p>
            </div>
            <button
              onClick={handleLogout}
              className="p-1 rounded opacity-0 group-hover:opacity-100 hover:bg-gray-300 dark:hover:bg-gray-600 text-gray-500 transition-all"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {/* Overlay for mobile */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 bg-black/50 z-40 md:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Main Chat Area */}
      <div className="flex-1 flex flex-col relative min-w-0 h-full">
        
        {/* Header */}
        <header className="sticky top-0 z-20 flex items-center justify-between p-3 min-h-[60px] bg-white/80 dark:bg-[#0a0a0a]/80 backdrop-blur-sm">
          <div className="flex items-center gap-2">
            {!sidebarOpen && (
              <button
                onClick={() => setSidebarOpen(true)}
                className="p-2 rounded-md hover:bg-gray-100 dark:hover:bg-[#2f2f2f] transition-colors text-gray-500"
              >
                <Menu className="w-5 h-5" />
              </button>
            )}
            
            {/* Model Selector */}
            <div className="relative">
              <button
                onClick={() => setIsModelMenuOpen(!isModelMenuOpen)}
                className="flex items-center gap-2 px-3 py-1.5 rounded-lg hover:bg-gray-100 dark:hover:bg-[#2f2f2f] transition-colors text-lg font-semibold text-gray-700 dark:text-gray-200"
              >
                <span>{selectedModel === 'model-3' ? 'TinyLlama' : selectedModel === 'model-2' ? 'SmolLM2' : 'Gemma 3'}</span>
                <ChevronDown className="w-4 h-4 text-gray-400" />
              </button>
              
              {isModelMenuOpen && (
                <div className="absolute top-full left-0 mt-1 w-48 py-1 rounded-lg bg-white dark:bg-[#2f2f2f] border border-gray-200 dark:border-gray-700 shadow-xl z-50">
                  <button onClick={() => { setSelectedModel('model-1'); setIsModelMenuOpen(false); }} className={`w-full text-left px-4 py-2 text-sm transition-colors ${selectedModel === 'model-1' ? 'bg-gray-100 dark:bg-gray-800' : 'hover:bg-gray-50 dark:hover:bg-gray-700'}`}>
                    Gemma 3
                  </button>
                  <button onClick={() => { setSelectedModel('model-2'); setIsModelMenuOpen(false); }} className={`w-full text-left px-4 py-2 text-sm transition-colors ${selectedModel === 'model-2' ? 'bg-gray-100 dark:bg-gray-800' : 'hover:bg-gray-50 dark:hover:bg-gray-700'}`}>
                    SmolLM2
                  </button>
                  <button onClick={() => { setSelectedModel('model-3'); setIsModelMenuOpen(false); }} className={`w-full text-left px-4 py-2 text-sm transition-colors ${selectedModel === 'model-3' ? 'bg-gray-100 dark:bg-gray-800' : 'hover:bg-gray-50 dark:hover:bg-gray-700'}`}>
                    TinyLlama
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto w-full scroll-smooth no-scrollbar">
          {messages.length === 0 && !isFetchingHistory && !isGenerating ? (
            <div className="flex flex-col items-center justify-center h-full px-4 text-center pb-20">
              <div className="w-16 h-16 rounded-full bg-gray-100 dark:bg-[#2f2f2f] flex items-center justify-center mb-6">
                <Box className="w-8 h-8 text-gray-900 dark:text-white" />
              </div>
              <h2 className="text-2xl font-medium mb-8">How can I help you today?</h2>
              
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 w-full max-w-2xl">
                {[
                  { icon: MessageCircle, title: "Draft an email", desc: "Write a professional email" },
                  { icon: Zap, title: "Explain a concept", desc: "Quantum computing simplified" },
                  { icon: Globe, title: "Generate ideas", desc: "Startup business brainstorm" },
                  { icon: Command, title: "Code assistance", desc: "React component help" },
                ].map((item, idx) => (
                  <button
                    key={idx}
                    onClick={() => setInput(item.desc)}
                    className="flex flex-col items-start p-4 rounded-xl border border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-[#151515] transition-colors text-left"
                  >
                    <h3 className="font-medium text-sm mb-1">{item.title}</h3>
                    <p className="text-xs text-gray-500 dark:text-gray-400">{item.desc}</p>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="max-w-3xl mx-auto w-full pb-32">
               {isFetchingHistory && messages.length === 0 ? (
                  <div className="flex h-full flex-col items-center justify-center pt-20 text-gray-400">
                    <Loader2 className="w-6 h-6 animate-spin mb-4" />
                  </div>
               ) : (
                 <div className="flex flex-col gap-6 p-4">
                    {messages.map((msg) => {
                      if (msg.role === "ai" && !msg.text && !msg.image && !msg.audioUrl) return null;

                      return (
                        <div key={msg.id} className="w-full flex">
                          {/* User Message */}
                          {msg.role === 'user' ? (
                            <div className="max-w-[80%] ml-auto bg-gray-100 dark:bg-[#151515] text-gray-900 dark:text-white px-5 py-3.5 rounded-3xl rounded-tr-sm text-[15px] leading-relaxed border border-transparent dark:border-gray-800">
                              {msg.text}
                            </div>
                          ) : (
                            /* AI Message */
                            <div className="w-full flex items-start gap-4">
                              <div className="w-8 h-8 rounded-full border border-gray-200 dark:border-gray-700 flex items-center justify-center shrink-0 mt-0.5">
                                <Box className="w-4 h-4 text-gray-700 dark:text-gray-300" />
                              </div>
                              <div className="flex-1 min-w-0">
                                <div className="text-[15px] leading-relaxed text-gray-800 dark:text-gray-200">
                                  <MarkdownRenderer content={msg.text} />
                                </div>
                                <div className="flex items-center gap-2 mt-2 opacity-0 hover:opacity-100 transition-opacity focus-within:opacity-100">
                                  <button onClick={() => copyToClipboard(msg.text)} className="p-1 rounded text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors">
                                    <Copy className="w-4 h-4" />
                                  </button>
                                  <button onClick={() => handleFeedback(msg.id, 'like')} className="p-1 rounded text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors">
                                    <ThumbsUp className="w-4 h-4" />
                                  </button>
                                  <button onClick={() => handleFeedback(msg.id, 'dislike')} className="p-1 rounded text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors">
                                    <ThumbsDown className="w-4 h-4" />
                                  </button>
                                </div>
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}

                    {isGenerating && messages.length > 0 && (
                      <div className="w-full flex items-start gap-4">
                        <div className="w-8 h-8 rounded-full border border-gray-200 dark:border-gray-700 flex items-center justify-center shrink-0 mt-0.5">
                          <Box className="w-4 h-4 text-gray-700 dark:text-gray-300" />
                        </div>
                        <div className="flex items-center h-8">
                           <div className="w-2 h-2 rounded-full bg-gray-400 animate-bounce mr-1"></div>
                           <div className="w-2 h-2 rounded-full bg-gray-400 animate-bounce mr-1" style={{ animationDelay: '0.15s' }}></div>
                           <div className="w-2 h-2 rounded-full bg-gray-400 animate-bounce" style={{ animationDelay: '0.3s' }}></div>
                        </div>
                      </div>
                    )}
                 </div>
               )}
               <div ref={messagesEndRef} className="h-4" />
            </div>
          )}
        </div>

        {/* Input Area */}
        <div className="absolute bottom-0 left-0 right-0 p-4 bg-gradient-to-t from-white via-white dark:from-[#0a0a0a] dark:via-[#0a0a0a] to-transparent pt-10 z-30">
           <div className="max-w-3xl mx-auto relative">
              
              {/* Metrics Overlay */}
              {streaming && metrics.ttft !== null && (
                 <div className="absolute -top-10 left-1/2 -translate-x-1/2 flex items-center gap-4 bg-gray-900 dark:bg-white text-white dark:text-black px-4 py-1.5 rounded-full text-[10px] font-mono tracking-widest uppercase font-bold shadow-lg opacity-90 transition-all z-40">
                    <span className="flex items-center gap-1"><div className="w-1.5 h-1.5 rounded-full bg-green-500 animate-pulse"></div> TTFT: {metrics.ttft}ms</span>
                    <span className="opacity-50">|</span>
                    <span>Tokens/sec: {metrics.tokensPerSec ? metrics.tokensPerSec.toFixed(1) : '...'}</span>
                 </div>
              )}

              <div className="relative flex items-end gap-2 p-2 rounded-2xl bg-gray-100 dark:bg-[#111] border border-transparent focus-within:border-gray-300 dark:focus-within:border-gray-600 transition-colors">
                
                <textarea
                  ref={textareaRef}
                  className="w-full max-h-[200px] min-h-[44px] py-3 px-3 bg-transparent border-0 focus:ring-0 focus:outline-none placeholder:text-gray-500 dark:placeholder:text-gray-400 text-gray-900 dark:text-white resize-none text-[15px] leading-relaxed no-scrollbar"
                  placeholder="Message Inference Mesh..."
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleKeyDown}
                  disabled={isGenerating || streaming || recorderStatus === "recording"}
                  rows={1}
                />

                {isGenerating || streaming ? (
                  <button
                    onClick={stopGeneration}
                    className="mb-1 mr-1 p-2 rounded-full bg-gray-800 dark:bg-white text-white dark:text-black flex-shrink-0"
                  >
                    <div className="w-4 h-4 flex items-center justify-center">
                      <div className="w-2 h-2 bg-current rounded-sm" />
                    </div>
                  </button>
                ) : (
                  <button
                    onClick={() => sendMessage()}
                    disabled={recorderStatus === "recording" || (!input.trim() && !selectedImage)}
                    className={`mb-1 mr-1 p-2 rounded-full flex-shrink-0 transition-colors ${input.trim() || selectedImage
                      ? "bg-gray-800 hover:bg-gray-900 dark:bg-white dark:hover:bg-gray-200 text-white dark:text-black"
                      : "bg-gray-300 dark:bg-gray-600 text-white dark:text-gray-400 cursor-not-allowed"
                      }`}
                  >
                    <Send className="w-4 h-4" />
                  </button>
                )}
              </div>
              <div className="text-center mt-2">
                <p className="text-[11px] text-gray-500 dark:text-gray-400">
                  Inference Mesh can make mistakes. Verify important information.
                </p>
              </div>
           </div>
        </div>

      </div>
    </div>
  );
}