"use client";
import { useState, useEffect } from 'react'
import { supabase } from '@/lib/supabase'
import { Box, Sun, Moon } from 'lucide-react'

export default function LoginGate({ onJoin }: { onJoin: (mode: 'guest' | 'auth', name: string) => void }) {
    const [guestName, setGuestName] = useState("")
    const [loading, setLoading] = useState(false)
    const [isDark, setIsDark] = useState(true)

    useEffect(() => {
        setIsDark(document.documentElement.classList.contains('dark'))
    }, [])

    const toggleTheme = () => {
        if (isDark) {
            document.documentElement.classList.remove('dark')
            localStorage.setItem('theme', 'light')
            setIsDark(false)
        } else {
            document.documentElement.classList.add('dark')
            localStorage.setItem('theme', 'dark')
            setIsDark(true)
        }
    }

    const handleGuestJoin = () => {
        if (!guestName.trim()) return
        onJoin('guest', guestName)
    }

    const handleGoogleLogin = async () => {
        setLoading(true)
        const origin = typeof window !== 'undefined' ? window.location.origin : ''
        
        await supabase.auth.signInWithOAuth({
            provider: 'google',
            options: {
                redirectTo: `${origin}/auth/callback?next=/chat`,
            },
        })
    }



    return (
        <div className="flex flex-col items-center justify-center min-h-[100dvh] bg-white dark:bg-[#0a0a0a] text-gray-900 dark:text-gray-100 px-4 py-8 font-sans transition-colors duration-200">
            <div className="absolute top-4 right-4">
                <button 
                    onClick={toggleTheme} 
                    className="p-2 rounded-full hover:bg-gray-100 dark:hover:bg-[#2f2f2f] transition-colors text-gray-500 dark:text-gray-400"
                    aria-label="Toggle theme"
                >
                    {isDark ? <Sun className="w-5 h-5" /> : <Moon className="w-5 h-5" />}
                </button>
            </div>
            
            <div className="mb-12 flex flex-col items-center">
                <div className="w-16 h-16 rounded-2xl bg-gray-100 dark:bg-[#2f2f2f] flex items-center justify-center mb-6">
                    <Box className="w-8 h-8 text-gray-900 dark:text-white" />
                </div>
                <h1 className="text-3xl md:text-4xl font-medium tracking-tight mb-3">
                    Inference Mesh
                </h1>
                <p className="text-gray-500 dark:text-gray-400 text-sm md:text-base">
                    Sign in to continue
                </p>
            </div>

            <div className="w-full max-w-sm space-y-6">
                
                {/* Guest Section */}
                <div className="space-y-3">
                    <label className="text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase tracking-wider block">
                        Quick Access (Guest)
                    </label>
                    <div className="flex flex-col sm:flex-row gap-3">
                        <input
                            type="text"
                            placeholder="Enter display name"
                            className="flex-1 bg-gray-100 dark:bg-[#111] border border-transparent focus:border-gray-300 dark:focus:border-gray-600 rounded-lg px-4 py-3 outline-none transition-colors text-sm"
                            value={guestName}
                            onChange={(e) => setGuestName(e.target.value)}
                            onKeyDown={(e) => e.key === 'Enter' && handleGuestJoin()}
                        />
                        <button
                            onClick={handleGuestJoin}
                            className="bg-gray-900 dark:bg-white text-white dark:text-gray-900 hover:bg-gray-800 dark:hover:bg-gray-200 px-6 py-3 rounded-lg font-medium transition-colors text-sm whitespace-nowrap"
                        >
                            Join
                        </button>
                    </div>
                </div>

                <div className="relative py-4">
                    <div className="absolute inset-0 flex items-center">
                        <div className="w-full border-t border-gray-200 dark:border-gray-700"></div>
                    </div>
                    <div className="relative flex justify-center text-xs uppercase font-medium">
                        <span className="bg-white dark:bg-[#0a0a0a] px-4 text-gray-400 dark:text-gray-500">
                            Or access full features
                        </span>
                    </div>
                </div>

                {/* Auth Section */}
                <div className="flex flex-col gap-3">
                    <button
                        onClick={handleGoogleLogin}
                        disabled={loading}
                        className="w-full bg-white dark:bg-transparent text-gray-700 dark:text-gray-200 border border-gray-300 dark:border-gray-600 hover:bg-gray-50 dark:hover:bg-[#2f2f2f] py-3 rounded-lg font-medium flex items-center justify-center gap-3 transition-colors text-sm"
                    >
                        {loading ? (
                            <span className="text-gray-500">Connecting...</span>
                        ) : (
                            <>
                                <svg className="w-5 h-5" viewBox="0 0 24 24">
                                    <path d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" fill="#4285F4" />
                                    <path d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" fill="#34A853" />
                                    <path d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" fill="#FBBC05" />
                                    <path d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" fill="#EA4335" />
                                </svg>
                                Continue with Google
                            </>
                        )}
                    </button>

                </div>
            </div>
            
            <div className="absolute bottom-8 text-xs text-gray-400 dark:text-gray-500">
                &copy; {new Date().getFullYear()} Inference Mesh
            </div>
        </div>
    )
}
