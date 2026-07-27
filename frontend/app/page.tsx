"use client";

import Link from "next/link";
import { ArrowRight, Box, Terminal, Database, Zap, Github, Server, Laptop, Cpu } from "lucide-react";
import { ThemeToggle } from "./components/ThemeToggle";
import { motion } from "framer-motion";
import { useEffect, useState } from "react";

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-white dark:bg-[#0a0a0a] text-gray-900 dark:text-gray-100 font-sans transition-colors duration-200 overflow-hidden">
      
      {/* Background Dot Pattern */}
      <div className="absolute inset-0 z-0 opacity-[0.03] dark:opacity-[0.05] pointer-events-none" 
           style={{ backgroundImage: 'radial-gradient(circle at 1px 1px, currentcolor 1px, transparent 0)', backgroundSize: '24px 24px' }} 
      />
      <div className="absolute inset-0 z-0 bg-gradient-to-b from-transparent via-white/50 to-white dark:via-[#0a0a0a]/80 dark:to-[#0a0a0a] pointer-events-none" />

      {/* Navigation */}
      <nav className="fixed top-0 w-full z-50 border-b border-gray-200 dark:border-white/5 bg-white/80 dark:bg-[#0a0a0a]/80 backdrop-blur-md">
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
          <motion.div 
            initial={{ opacity: 0, x: -20 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.5 }}
            className="flex items-center gap-2"
          >
            <div className="w-8 h-8 rounded bg-gray-900 dark:bg-white flex items-center justify-center shadow-[0_0_15px_rgba(0,0,0,0.1)] dark:shadow-[0_0_15px_rgba(255,255,255,0.2)]">
              <Box className="w-5 h-5 text-white dark:text-black" />
            </div>
            <span className="font-bold text-lg tracking-tight">
              Inference Mesh
            </span>
          </motion.div>
          <motion.div 
            initial={{ opacity: 0, x: 20 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.5 }}
            className="flex items-center gap-2 md:gap-4"
          >
            <a 
              href="https://github.com/sumitchintanwar/inference-mesh" 
              target="_blank" 
              rel="noopener noreferrer"
              className="p-2 rounded-full hover:bg-gray-100 dark:hover:bg-[#2f2f2f] transition-colors text-gray-500 dark:text-gray-400"
              aria-label="GitHub Repository"
            >
              <Github className="w-5 h-5" />
            </a>
            <ThemeToggle />
            <Link 
              href="/chat" 
              className="ml-2 flex items-center gap-2 text-sm font-semibold px-4 py-2 rounded bg-gray-900 text-white dark:bg-white dark:text-black hover:bg-gray-800 dark:hover:bg-gray-200 transition-colors shadow-lg"
            >
              Launch
              <ArrowRight className="w-4 h-4" />
            </Link>
          </motion.div>
        </div>
      </nav>

      {/* Hero Section */}
      <main className="relative z-10 pt-32 pb-16 md:pt-48 md:pb-24 px-6 flex flex-col items-center">
        <div className="max-w-4xl mx-auto flex flex-col items-center text-center">
          
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.1 }}
            className="flex items-center gap-2 px-3 py-1.5 mb-8 rounded-full border border-gray-200 dark:border-gray-800 bg-white/50 dark:bg-[#111]/50 backdrop-blur-sm text-xs font-semibold uppercase tracking-widest text-gray-500 dark:text-gray-400 shadow-sm"
          >
            <span className="relative flex h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75"></span>
              <span className="relative inline-flex rounded-full h-2 w-2 bg-green-500 dark:bg-green-400"></span>
            </span>
            System v1.0 Online
          </motion.div>

          <motion.h1 
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.2 }}
            className="text-5xl md:text-7xl font-bold tracking-tighter mb-6 leading-tight text-gray-900 dark:text-white"
          >
            Local AI. <br className="hidden md:block" />
            Infinite Scale.
          </motion.h1>

          <motion.p 
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.3 }}
            className="text-lg md:text-xl text-gray-500 dark:text-gray-400 mb-10 max-w-2xl font-light"
          >
            A highly-scalable distributed inference architecture. It features a high-throughput Go gateway orchestrating real-time SSE streams from decoupled PyTorch gRPC workers, paired with Supabase for seamless edge-to-cloud state synchronization.
          </motion.p>

          <motion.div 
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.4 }}
            className="flex flex-col sm:flex-row items-center gap-4 w-full sm:w-auto"
          >
            <Link 
              href="/chat"
              className="w-full sm:w-auto h-12 px-8 rounded bg-gray-900 dark:bg-white text-white dark:text-black font-semibold flex items-center justify-center gap-2 hover:bg-gray-800 dark:hover:bg-gray-200 transition-colors shadow-xl"
            >
              Enter Workspace
              <ArrowRight className="w-4 h-4" />
            </Link>
          </motion.div>
        </div>

        {/* Streaming Code Animation */}
        <motion.div
          initial={{ opacity: 0, y: 40 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, delay: 0.6 }}
          className="mt-20 w-full max-w-3xl mx-auto rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#111] overflow-hidden shadow-2xl relative"
        >
          <div className="absolute top-0 w-full h-[1px] bg-gradient-to-r from-transparent via-gray-400 dark:via-gray-500 to-transparent opacity-50"></div>
          <div className="flex items-center px-4 py-3 border-b border-gray-100 dark:border-gray-800 bg-gray-50 dark:bg-[#151515]">
            <div className="flex gap-2">
              <div className="w-3 h-3 rounded-full bg-gray-300 dark:bg-gray-700"></div>
              <div className="w-3 h-3 rounded-full bg-gray-300 dark:bg-gray-700"></div>
              <div className="w-3 h-3 rounded-full bg-gray-300 dark:bg-gray-700"></div>
            </div>
            <div className="mx-auto text-xs font-mono font-medium text-gray-500">grpc_stream.log</div>
          </div>
          <div className="p-4 md:p-6 font-mono text-xs md:text-sm text-gray-600 dark:text-gray-400 overflow-hidden h-[180px] relative">
            <StreamingCode />
            <div className="absolute bottom-0 left-0 right-0 h-12 bg-gradient-to-t from-white dark:from-[#111] to-transparent pointer-events-none"></div>
          </div>
        </motion.div>
      </main>

      {/* Features Section */}
      <section className="relative z-10 py-24 border-t border-gray-200 dark:border-white/5 bg-gray-50 dark:bg-[#111]">
        <div className="max-w-6xl mx-auto px-6">
           <div className="grid grid-cols-1 md:grid-cols-3 gap-12">
              <Feature 
                icon={<Terminal className="w-5 h-5 text-gray-900 dark:text-white" />}
                title="gRPC Microservices"
                desc="High-performance backend. Real-time Server-Sent Events (SSE) stream tokens from a Go Gateway, backed by raw gRPC PyTorch workers."
                delay={0.1}
              />
              <Feature 
                icon={<Database className="w-5 h-5 text-gray-900 dark:text-white" />}
                title="Hybrid Architecture"
                desc="Heavy inference runs locally on isolated Docker nodes, while your chat sessions securely sync across devices via Supabase."
                delay={0.2}
              />
              <Feature 
                icon={<Zap className="w-5 h-5 text-gray-900 dark:text-white" />}
                title="Open Weights"
                desc="Swap between models like Gemma 3, SmolLM2, and TinyLlama seamlessly. The routing mesh handles the inference pipeline automatically."
                delay={0.3}
              />
           </div>
        </div>
      </section>

      <ArchitectureSection />
      
      <ModelsSection />

      {/* Footer */}
      <footer className="relative z-10 border-t border-gray-200 dark:border-white/5 py-12 bg-white dark:bg-[#0a0a0a]">
        <div className="max-w-6xl mx-auto px-6 flex flex-col md:flex-row justify-between items-center gap-4">
             <div className="flex items-center gap-2">
                <Box className="w-4 h-4 text-gray-500" />
                <span className="font-semibold text-sm text-gray-500">Inference Mesh</span>
             </div>
             <p className="text-sm text-gray-400 dark:text-gray-500">
               Developed by Sumit Chintanwar
             </p>
        </div>
      </footer>
    </div>
  );
}

function Feature({ icon, title, desc, delay }: { icon: React.ReactNode, title: string, desc: string, delay: number }) {
  return (
    <motion.div 
      initial={{ opacity: 0, y: 20 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true }}
      transition={{ duration: 0.5, delay }}
      className="flex flex-col items-start text-left group"
    >
      <div className="w-10 h-10 rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#1a1a1a] flex items-center justify-center mb-4 transition-transform group-hover:scale-110 shadow-sm">
        {icon}
      </div>
      <h3 className="font-bold mb-2 text-gray-900 dark:text-white">{title}</h3>
      <p className="text-sm text-gray-500 dark:text-gray-400 leading-relaxed">
        {desc}
      </p>
    </motion.div>
  );
}

const STREAM_LINES = [
  "> Connecting to gateway (172.20.0.1:8080)...",
  "> [SUCCESS] Connection established.",
  "> Initializing model-worker-1 [unsloth/gemma-3-270m-it]...",
  "> Model loaded into memory. (13.19s)",
  "> Received inference request: ID e6b8d9f7-af92...",
  "> Tokenizing input...",
  "> [STREAM START]",
  "  data: {\"text\":\"Hello! \"}",
  "  data: {\"text\":\"How \"}",
  "  data: {\"text\":\"can \"}",
  "  data: {\"text\":\"I \"}",
  "  data: {\"text\":\"assist \"}",
  "  data: {\"text\":\"you?\"}",
  "> [STREAM END] TTFT: 142ms | Tokens/sec: 42.1",
  "> Connection closed."
];

function StreamingCode() {
  const [lines, setLines] = useState<string[]>([]);

  useEffect(() => {
    let currentLine = 0;
    const interval = setInterval(() => {
      if (currentLine < STREAM_LINES.length) {
        setLines(prev => [...prev, STREAM_LINES[currentLine]]);
        currentLine++;
      } else {
        clearInterval(interval);
      }
    }, 400);

    return () => clearInterval(interval);
  }, []);

  return (
    <div className="flex flex-col gap-1.5">
      {lines.map((line, i) => (
        <motion.div 
          key={i} 
          initial={{ opacity: 0, x: -5 }} 
          animate={{ opacity: 1, x: 0 }}
          className={line?.includes('ERROR') ? 'text-gray-900 dark:text-white font-semibold' : line?.includes('SUCCESS') ? 'text-gray-900 dark:text-white font-semibold' : ''}
        >
          {line}
        </motion.div>
      ))}
      <motion.div
        animate={{ opacity: [1, 0, 1] }}
        transition={{ repeat: Infinity, duration: 0.8 }}
        className="w-2 h-4 bg-gray-500 dark:bg-gray-400 mt-1"
      />
    </div>
  );
}

function ArchitectureSection() {
  return (
    <section className="relative z-10 py-24 border-t border-gray-200 dark:border-white/5 bg-white dark:bg-[#0a0a0a] overflow-hidden">
      <div className="max-w-6xl mx-auto px-6">
        <div className="text-center mb-16">
          <h2 className="text-3xl md:text-4xl font-bold tracking-tight mb-4 text-gray-900 dark:text-white">Built for Scale</h2>
          <p className="text-gray-500 dark:text-gray-400 max-w-2xl mx-auto">
            The Inference Mesh architecture routes your requests instantly from browser to GPU.
          </p>
        </div>

        <div className="relative max-w-4xl mx-auto flex flex-col md:flex-row items-center justify-between gap-12 md:gap-0">
           {/* Animated connection lines */}
           <div className="absolute top-1/2 left-[10%] w-[80%] h-[2px] hidden md:block bg-gradient-to-r from-transparent via-gray-200 dark:via-gray-800 to-transparent -translate-y-1/2 z-0 overflow-hidden">
             <motion.div 
               animate={{ x: ["-10%", "110%"] }}
               transition={{ repeat: Infinity, duration: 1.5, ease: "linear" }}
               className="h-full w-32 bg-gradient-to-r from-transparent via-gray-500 dark:via-gray-400 to-transparent"
             />
           </div>
           
           {/* Client */}
           <motion.div 
             initial={{ opacity: 0, x: -20 }}
             whileInView={{ opacity: 1, x: 0 }}
             viewport={{ once: true }}
             className="relative z-10 flex flex-col items-center gap-3 bg-white dark:bg-[#111] p-6 rounded-2xl border border-gray-200 dark:border-gray-800 shadow-xl"
           >
             <div className="w-16 h-16 rounded-full bg-gray-100 dark:bg-[#1a1a1a] flex items-center justify-center">
               <Laptop className="w-8 h-8 text-gray-700 dark:text-gray-300" />
             </div>
             <span className="font-semibold text-sm">Client</span>
           </motion.div>

           {/* Go Gateway */}
           <motion.div 
             initial={{ opacity: 0, y: 20 }}
             whileInView={{ opacity: 1, y: 0 }}
             viewport={{ once: true }}
             transition={{ delay: 0.2 }}
             className="relative z-10 flex flex-col items-center gap-3 bg-white dark:bg-[#111] p-6 rounded-2xl border border-gray-200 dark:border-gray-800 shadow-xl"
           >
             <div className="w-16 h-16 rounded-full bg-gray-900 dark:bg-white flex items-center justify-center relative">
               <div className="absolute inset-0 rounded-full border border-gray-400 dark:border-gray-500 animate-ping opacity-20"></div>
               <Server className="w-8 h-8 text-white dark:text-black" />
             </div>
             <span className="font-semibold text-sm">Go Gateway</span>
             <span className="text-[10px] uppercase tracking-widest text-gray-400">SSE / gRPC Bridge</span>
           </motion.div>

           {/* Python Workers */}
           <motion.div 
             initial={{ opacity: 0, x: 20 }}
             whileInView={{ opacity: 1, x: 0 }}
             viewport={{ once: true }}
             transition={{ delay: 0.4 }}
             className="relative z-10 flex flex-col items-center gap-3 bg-white dark:bg-[#111] p-6 rounded-2xl border border-gray-200 dark:border-gray-800 shadow-xl"
           >
             <div className="w-16 h-16 rounded-full bg-gray-100 dark:bg-[#1a1a1a] flex items-center justify-center">
               <Cpu className="w-8 h-8 text-gray-700 dark:text-gray-300" />
             </div>
             <span className="font-semibold text-sm">Python Workers</span>
             <span className="text-[10px] uppercase tracking-widest text-gray-400">PyTorch / HuggingFace</span>
           </motion.div>
        </div>
      </div>
    </section>
  );
}

function ModelsSection() {
  return (
    <section className="relative z-10 py-24 border-t border-gray-200 dark:border-white/5 bg-gray-50 dark:bg-[#111]">
      <div className="max-w-6xl mx-auto px-6">
        <div className="text-center mb-16">
          <h2 className="text-3xl md:text-4xl font-bold tracking-tight mb-4 text-gray-900 dark:text-white">Supported Models</h2>
          <p className="text-gray-500 dark:text-gray-400 max-w-2xl mx-auto">
            Hot-swap between cutting-edge open-weight models instantly.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-8 max-w-6xl mx-auto">
           {/* Gemma */}
           <motion.div 
             initial={{ opacity: 0, y: 20 }}
             whileInView={{ opacity: 1, y: 0 }}
             viewport={{ once: true }}
             className="p-8 rounded-2xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#151515] flex flex-col items-start hover:border-gray-400 dark:hover:border-gray-600 transition-colors"
           >
             <div className="flex items-center gap-3 mb-6">
               <div className="w-10 h-10 rounded-lg bg-gray-900 dark:bg-white flex items-center justify-center">
                 <Box className="w-5 h-5 text-white dark:text-black" />
               </div>
               <div>
                 <h3 className="font-bold text-xl text-gray-900 dark:text-white">Gemma 3</h3>
                 <p className="text-sm text-gray-500">Google DeepMind</p>
               </div>
             </div>
             
             <div className="w-full space-y-3 mb-6">
               <div className="flex justify-between border-b border-gray-100 dark:border-gray-800 pb-2">
                 <span className="text-sm text-gray-500">Parameters</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">270M</span>
               </div>
               <div className="flex justify-between border-b border-gray-100 dark:border-gray-800 pb-2">
                 <span className="text-sm text-gray-500">Context Window</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">8k Tokens</span>
               </div>
               <div className="flex justify-between pb-2">
                 <span className="text-sm text-gray-500">Avg. Throughput</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">Up to 80 tk/s</span>
               </div>
             </div>
           </motion.div>

           {/* SmolLM2 */}
           <motion.div 
             initial={{ opacity: 0, y: 20 }}
             whileInView={{ opacity: 1, y: 0 }}
             viewport={{ once: true }}
             transition={{ delay: 0.1 }}
             className="p-8 rounded-2xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#151515] flex flex-col items-start hover:border-gray-400 dark:hover:border-gray-600 transition-colors"
           >
             <div className="flex items-center gap-3 mb-6">
               <div className="w-10 h-10 rounded-lg bg-gray-200 dark:bg-[#2f2f2f] flex items-center justify-center">
                 <Box className="w-5 h-5 text-gray-700 dark:text-gray-300" />
               </div>
               <div>
                 <h3 className="font-bold text-xl text-gray-900 dark:text-white">SmolLM2</h3>
                 <p className="text-sm text-gray-500">HuggingFace</p>
               </div>
             </div>
             
             <div className="w-full space-y-3 mb-6">
               <div className="flex justify-between border-b border-gray-100 dark:border-gray-800 pb-2">
                 <span className="text-sm text-gray-500">Parameters</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">1.7B</span>
               </div>
               <div className="flex justify-between border-b border-gray-100 dark:border-gray-800 pb-2">
                 <span className="text-sm text-gray-500">Context Window</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">8k Tokens</span>
               </div>
               <div className="flex justify-between pb-2">
                 <span className="text-sm text-gray-500">Avg. Throughput</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">Up to 60 tk/s</span>
               </div>
             </div>
           </motion.div>

           {/* TinyLlama */}
           <motion.div 
             initial={{ opacity: 0, y: 20 }}
             whileInView={{ opacity: 1, y: 0 }}
             viewport={{ once: true }}
             transition={{ delay: 0.2 }}
             className="p-8 rounded-2xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-[#151515] flex flex-col items-start hover:border-gray-400 dark:hover:border-gray-600 transition-colors"
           >
             <div className="flex items-center gap-3 mb-6">
               <div className="w-10 h-10 rounded-lg bg-gray-200 dark:bg-[#2f2f2f] flex items-center justify-center">
                 <Box className="w-5 h-5 text-gray-700 dark:text-gray-300" />
               </div>
               <div>
                 <h3 className="font-bold text-xl text-gray-900 dark:text-white">TinyLlama</h3>
                 <p className="text-sm text-gray-500">TinyLlama Project</p>
               </div>
             </div>
             
             <div className="w-full space-y-3 mb-6">
               <div className="flex justify-between border-b border-gray-100 dark:border-gray-800 pb-2">
                 <span className="text-sm text-gray-500">Parameters</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">1.1B</span>
               </div>
               <div className="flex justify-between border-b border-gray-100 dark:border-gray-800 pb-2">
                 <span className="text-sm text-gray-500">Context Window</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">2k Tokens</span>
               </div>
               <div className="flex justify-between pb-2">
                 <span className="text-sm text-gray-500">Avg. Throughput</span>
                 <span className="text-sm font-mono text-gray-900 dark:text-gray-200">Up to 60 tk/s</span>
               </div>
             </div>
           </motion.div>
        </div>
        <div className="text-center mt-12">
          <p className="text-xs text-gray-400 dark:text-gray-500">* Maximum throughput requires dedicated GPU hardware (CUDA/MPS). CPU fallback will be significantly slower.</p>
        </div>
      </div>
    </section>
  );
}