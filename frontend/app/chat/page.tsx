"use client";

import { Session } from "@supabase/supabase-js";
import { useState, useEffect } from "react";
import ChatComponent from "../components/ChatComponent";
import LoginGate from "../components/LoginGate";
import { supabase } from "@/lib/supabase";

export default function ChatPage() {
  const [accessMode, setAccessMode] = useState<'guest' | 'auth' | null>(null);
  const [guestName, setGuestName] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    // Check if user is already logged in
    const initSession = async () => {
      const { data: { session } } = await supabase.auth.getSession();
      if (session) {
        setSession(session);
        setAccessMode('auth');
      }
      setIsLoading(false);
    };
    initSession();

    // Listen for auth changes
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      setSession(session);
      if (session) {
        setAccessMode('auth');
      }
    });

    return () => subscription.unsubscribe();
  }, [isLoading]);

  const handleJoin = (mode: 'guest' | 'auth', name: string) => {
    setAccessMode(mode);
    setGuestName(name);
  };

  if (isLoading) {
    return (
      <div className="flex h-[100dvh] w-full items-center justify-center p-0 md:p-6 lg:p-8">
        {/* Glass Container Skeleton */}
        <div className="relative flex h-full w-full max-w-[1400px] overflow-hidden rounded-none md:rounded-3xl border-0 md:border border-white/40 bg-white/30 shadow-none md:shadow-2xl backdrop-blur-xl ring-0 md:ring-1 ring-white/10 md:h-[90vh]">
          
          {/* Sidebar Skeleton */}
          <div className="w-80 border-r border-white/20 flex flex-col hidden md:flex bg-white/40">
            <div className="p-6 border-b border-white/10 flex items-center gap-3">
               <div className="h-10 w-10 rounded-xl bg-white/50 animate-pulse"></div>
               <div className="h-6 w-24 bg-white/50 rounded animate-pulse"></div>
            </div>
            <div className="p-4">
               <div className="h-12 w-full rounded-xl bg-white/50 animate-pulse"></div>
            </div>
            <div className="flex-1 px-4 py-2 space-y-3">
               <div className="h-4 w-16 bg-white/30 rounded animate-pulse mb-4"></div>
               {[1, 2, 3].map(i => (
                 <div key={i} className="h-12 w-full rounded-xl bg-white/30 animate-pulse"></div>
               ))}
            </div>
            <div className="p-4 border-t border-white/10">
               <div className="h-14 w-full rounded-xl bg-white/50 animate-pulse"></div>
            </div>
          </div>

          {/* Main Area Skeleton */}
          <div className="flex-1 flex flex-col h-full bg-white/20 relative">
             <div className="h-16 md:h-20 border-b border-white/5 bg-white/10"></div>
             
             <div className="flex-1 flex flex-col items-center justify-center">
                <div className="flex flex-col items-center gap-4">
                  <div className="h-12 w-12 rounded-xl bg-white/50 flex items-center justify-center shadow-lg">
                    <div className="h-6 w-6 rounded-full border-2 border-indigo-600 border-t-transparent animate-spin"></div>
                  </div>
                  <p className="text-slate-600 font-medium text-sm tracking-wide animate-pulse">Initializing LLM Chat...</p>
                </div>
             </div>

             <div className="p-4 md:p-6">
                <div className="max-w-4xl mx-auto h-14 md:h-16 rounded-[1.5rem] bg-white/40 animate-pulse"></div>
             </div>
          </div>

        </div>
      </div>
    );
  }

  if (!accessMode) {
    return <LoginGate onJoin={handleJoin} />;
  }

  return (
    <ChatComponent
      session={session}
      guestName={guestName}
      isGuest={accessMode === 'guest'}
    />
  );
}
