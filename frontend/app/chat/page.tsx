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
      <div className="flex h-[100dvh] w-full bg-white dark:bg-[#212121] overflow-hidden">
        
        {/* Sidebar Skeleton */}
        <div className="w-64 border-r border-gray-200 dark:border-gray-800 flex-col hidden md:flex bg-gray-50 dark:bg-[#1a1a1a]">
          <div className="p-4 border-b border-gray-200 dark:border-gray-800 flex items-center gap-3">
             <div className="h-8 w-8 rounded-lg bg-gray-200 dark:bg-[#2f2f2f] animate-pulse"></div>
             <div className="h-5 w-24 bg-gray-200 dark:bg-[#2f2f2f] rounded animate-pulse"></div>
          </div>
          <div className="p-3">
             <div className="h-10 w-full rounded-lg bg-gray-200 dark:bg-[#2f2f2f] animate-pulse"></div>
          </div>
          <div className="flex-1 px-3 py-2 space-y-2">
             {[1, 2, 3].map(i => (
               <div key={i} className="h-8 w-full rounded-md bg-gray-200 dark:bg-[#2f2f2f] animate-pulse"></div>
             ))}
          </div>
        </div>

        {/* Main Area Skeleton */}
        <div className="flex-1 flex flex-col h-full bg-white dark:bg-[#212121] relative">
           <div className="h-14 border-b border-gray-200 dark:border-gray-800 bg-white dark:bg-[#212121]"></div>
           
           <div className="flex-1 flex flex-col items-center justify-center">
              <div className="flex flex-col items-center gap-4">
                <div className="h-12 w-12 rounded-xl bg-gray-100 dark:bg-[#2f2f2f] flex items-center justify-center">
                  <div className="h-6 w-6 rounded-full border-2 border-gray-400 dark:border-gray-500 border-t-transparent animate-spin"></div>
                </div>
                <p className="text-gray-500 dark:text-gray-400 font-medium text-sm tracking-wide animate-pulse">Initializing...</p>
              </div>
           </div>

           <div className="p-4 bg-gradient-to-t from-white via-white dark:from-[#212121] dark:via-[#212121] to-transparent pt-10 absolute bottom-0 w-full">
              <div className="max-w-3xl mx-auto h-12 rounded-2xl bg-gray-100 dark:bg-[#2f2f2f] animate-pulse"></div>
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
