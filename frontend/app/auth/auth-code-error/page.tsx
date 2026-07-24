import Link from "next/link";
import { AlertTriangle } from "lucide-react";

export default function AuthErrorPage() {
  return (
    <div className="flex h-screen w-full items-center justify-center bg-[#0B0F19] text-white">
      <div className="flex flex-col items-center gap-6 max-w-md text-center p-8 bg-white/5 border border-white/10 rounded-2xl backdrop-blur-xl">
        <div className="p-4 rounded-full bg-red-500/10 text-red-500">
          <AlertTriangle className="w-10 h-10" />
        </div>
        
        <h1 className="text-2xl font-bold">Authentication Error</h1>
        
        <p className="text-gray-400">
          We encountered an issue while trying to sign you in. This could be due to an expired link or a network interruption.
        </p>

        <div className="flex gap-4 w-full mt-2">
          <Link 
            href="/"
            className="flex-1 py-3 rounded-lg bg-indigo-600 hover:bg-indigo-500 font-medium transition-colors"
          >
            Go Home
          </Link>
          <Link 
            href="/chat"
            className="flex-1 py-3 rounded-lg bg-white/10 hover:bg-white/20 font-medium transition-colors"
          >
            Try Again
          </Link>
        </div>
      </div>
    </div>
  );
}
