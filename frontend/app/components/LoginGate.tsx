"use client";
import { useState } from 'react'
import { supabase } from '@/lib/supabase' // Adjust path based on where you put lib

export default function LoginGate({ onJoin }: { onJoin: (mode: 'guest' | 'auth', name: string) => void }) {
    const [guestName, setGuestName] = useState("")
    const [loading, setLoading] = useState(false)

    const handleGuestJoin = () => {
        if (!guestName.trim()) return
        onJoin('guest', guestName)
    }

    const handleGoogleLogin = async () => {
        setLoading(true)
        // Get the current URL (e.g., http://localhost:3000 or https://your-app.vercel.app)
        const origin = typeof window !== 'undefined' ? window.location.origin : ''
        
        await supabase.auth.signInWithOAuth({
            provider: 'google',
            options: {
                redirectTo: `${origin}/auth/callback?next=/chat`,
            },
        })
    }

    return (
        <div className="flex flex-col items-center justify-center min-h-[100dvh] bg-[#0B0F19] text-white px-4 py-6 space-y-6 md:space-y-8">
            <div className="text-center space-y-2">
                <h1 className="text-4xl md:text-5xl font-bold bg-gradient-to-r from-violet-400 to-indigo-500 text-transparent bg-clip-text">
                    LLM Chat
                </h1>
                <p className="text-gray-400 text-sm md:text-base">Multimodal Inference Engine</p>
            </div>

            <div className="bg-gray-800/50 backdrop-blur-xl p-6 md:p-8 rounded-2xl shadow-2xl w-full max-w-md border border-gray-700/50 space-y-6 md:space-y-8">

                {/* Guest Section */}
                <div className="space-y-4">
                    <div className="flex flex-col space-y-2">
                        <label className="text-sm font-medium text-gray-300">Quick Access (Guest)</label>
                        <div className="flex gap-2">
                            <input
                                type="text"
                                placeholder="Enter display name..."
                                className="flex-1 bg-gray-900/50 border border-gray-600 rounded-lg px-4 py-2 focus:ring-2 focus:ring-indigo-500 outline-none transition text-sm md:text-base"
                                value={guestName}
                                onChange={(e) => setGuestName(e.target.value)}
                                onKeyDown={(e) => e.key === 'Enter' && handleGuestJoin()}
                            />
                            <button
                                onClick={handleGuestJoin}
                                className="bg-indigo-600 hover:bg-indigo-500 px-4 md:px-6 py-2 rounded-lg font-medium transition text-sm md:text-base whitespace-nowrap"
                            >
                                Join
                            </button>
                        </div>
                    </div>
                </div>

                <div className="relative">
                    <div className="absolute inset-0 flex items-center">
                        <div className="w-full border-t border-gray-700"></div>
                    </div>
                    <div className="relative flex justify-center text-[10px] md:text-xs uppercase">
                        <span className="bg-[#151b2b] px-2 text-gray-500 rounded">Or Access Full Features</span>
                    </div>
                </div>

                {/* Pro Section */}
                <button
                    onClick={handleGoogleLogin}
                    disabled={loading}
                    className="w-full bg-white text-gray-900 hover:bg-gray-100 py-2.5 md:py-3 rounded-lg font-bold flex items-center justify-center gap-3 transition text-sm md:text-base"
                >
                    {loading ? 'Connecting...' : (
                        <>
                            <svg className="w-5 h-5" viewBox="0 0 24 24">
                                <path d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" fill="#4285F4" />
                                <path d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" fill="#34A853" />
                                <path d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" fill="#FBBC05" />
                                <path d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" fill="#EA4335" />
                            </svg>
                            Sign in with Google
                        </>
                    )}
                </button>
            </div>
        </div>
    )
}
