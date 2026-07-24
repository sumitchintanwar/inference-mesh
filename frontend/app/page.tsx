import Link from "next/link";
import { 
  Cpu, 
  Zap, 
  Shield, 
  Layers, 
  ArrowRight, 
  Terminal, 
  Globe, 
  Server,
  Database,
  Code,
  CheckCircle2,
  GitBranch,
  Box
} from "lucide-react";

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-[#0B0F19] text-white selection:bg-indigo-500/30 overflow-x-hidden font-sans">
      
      {/* Background Effects */}
      <div className="fixed inset-0 z-0 pointer-events-none">
        <div className="absolute top-[-10%] left-[-10%] w-[50%] h-[50%] bg-violet-600/10 rounded-full blur-[120px]" />
        <div className="absolute bottom-[-10%] right-[-10%] w-[50%] h-[50%] bg-indigo-600/10 rounded-full blur-[120px]" />
        <div className="absolute inset-0 bg-[url('https://grainy-gradients.vercel.app/noise.svg')] opacity-20 brightness-100 contrast-150 mix-blend-overlay"></div>
      </div>

      {/* Navigation */}
      <nav className="fixed top-0 w-full z-50 border-b border-white/5 bg-[#0B0F19]/80 backdrop-blur-xl">
        <div className="max-w-7xl mx-auto px-4 md:px-6 h-16 md:h-20 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 md:w-10 md:h-10 rounded-xl bg-gradient-to-tr from-violet-600 to-indigo-600 flex items-center justify-center shadow-lg shadow-indigo-500/20 ring-1 ring-white/10">
              <Cpu className="w-5 h-5 md:w-6 md:h-6 text-white" />
            </div>
            <span className="font-bold text-lg md:text-xl tracking-tight text-white">
              LLM Chat
            </span>
          </div>
          <div className="flex items-center gap-4 md:gap-6">
            <a href="#architecture" className="hidden sm:block text-sm font-medium text-gray-400 hover:text-white transition-colors">Architecture</a>
            <a href="#stack" className="hidden sm:block text-sm font-medium text-gray-400 hover:text-white transition-colors">Stack</a>
            <Link 
href="#"
              className="hidden md:flex items-center gap-2 text-sm font-medium text-gray-400 hover:text-white transition-colors"
            >
              <GitBranch className="w-4 h-4" />
              Source
            </Link>
            <Link 
              href="/chat" 
              className="flex items-center gap-2 text-xs md:text-sm font-bold px-4 md:px-5 py-2 rounded-lg bg-white/10 border border-white/10 hover:bg-white/20 transition-all"
            >
              Live Demo
              <ArrowRight className="w-3 h-3 md:w-4 md:h-4" />
            </Link>
          </div>
        </div>
      </nav>

      {/* Hero Section */}
      <main className="relative z-10 pt-28 pb-16 md:pt-48 md:pb-32">
        <div className="max-w-7xl mx-auto px-4 md:px-6">
          <div className="flex flex-col items-start text-left max-w-4xl">
            
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-md bg-indigo-500/10 border border-indigo-500/20 text-[10px] md:text-xs font-mono text-indigo-400 mb-6">
              <Terminal className="w-3 h-3" />
              <span>DISTRIBUTED SYSTEM PROTOTYPE</span>
            </div>

            <h1 className="text-4xl sm:text-5xl md:text-7xl font-bold tracking-tighter mb-6 leading-[1.1]">
              Scalable E2E <br />
              <span className="text-transparent bg-clip-text bg-gradient-to-r from-violet-400 to-indigo-400">Inference Platform</span>
            </h1>

            <p className="text-base sm:text-lg md:text-xl text-gray-400 mb-8 md:mb-10 max-w-2xl leading-relaxed font-light">
              A personal engineering project demonstrating the implementation of a distributed, multimodal AI inference system. 
              Built to showcase proficiency in microservices, low-latency streaming, and system architecture.
            </p>

            <div className="flex flex-col sm:flex-row items-center gap-3 sm:gap-4 w-full sm:w-auto">
              <Link 
                href="/chat"
                className="w-full sm:w-auto h-12 px-8 rounded-lg bg-white text-black font-bold flex items-center justify-center gap-2 hover:bg-gray-100 transition-colors"
              >
                Enter System
                <ArrowRight className="w-4 h-4" />
              </Link>
              
              <Link 
                href="#"
                target="_blank"
                className="w-full sm:w-auto h-12 px-8 rounded-lg border border-white/20 bg-white/5 text-white font-medium flex items-center justify-center gap-2 hover:bg-white/10 transition-colors"
              >
                <GitBranch className="w-4 h-4" />
                View Source
              </Link>
            </div>

            {/* Tech Badge Grid */}
            <div className="mt-12 md:mt-16 pt-8 border-t border-white/5 w-full">
              <p className="text-xs font-mono text-gray-500 uppercase tracking-widest mb-4 md:mb-6">Core Technologies</p>
              <div className="flex flex-wrap gap-x-6 md:gap-x-8 gap-y-3 md:gap-y-4 text-gray-400 font-mono text-xs md:text-sm">
                <span className="flex items-center gap-2"><div className="w-2 h-2 rounded-full bg-white/20"></div>Next.js 16</span>
                <span className="flex items-center gap-2"><div className="w-2 h-2 rounded-full bg-teal-500/50"></div>FastAPI</span>
                <span className="flex items-center gap-2"><div className="w-2 h-2 rounded-full bg-blue-500/50"></div>gRPC / Protobuf</span>
                <span className="flex items-center gap-2"><div className="w-2 h-2 rounded-full bg-green-500/50"></div>Supabase</span>
                <span className="flex items-center gap-2"><div className="w-2 h-2 rounded-full bg-orange-500/50"></div>Docker</span>
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* Architecture Section */}
      <section id="architecture" className="py-16 md:py-24 border-t border-white/5 bg-black/20">
        <div className="max-w-7xl mx-auto px-4 md:px-6">
          <div className="mb-12 md:mb-16">
            <h2 className="text-2xl md:text-3xl font-bold mb-4">System Architecture</h2>
            <p className="text-base md:text-lg text-gray-400 max-w-2xl">
              Designed to solve the challenge of high-latency HTTP requests in AI applications by utilizing streaming gRPC for internal communication.
            </p>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-10 md:gap-12 lg:gap-24">
            
            {/* Diagram Representation */}
            <div className="space-y-6">
               <div className="relative bg-[#0F1420] border border-white/10 rounded-xl p-6 md:p-8">
                  <div className="absolute top-0 right-0 p-4 opacity-20">
                    <Layers className="w-16 h-16 md:w-24 md:h-24" />
                  </div>
                  
                  {/* Flow */}
                  <div className="space-y-6 md:space-y-8 relative z-10">
                    <div className="flex items-start gap-4">
                      <div className="mt-1 p-2 rounded bg-blue-500/10 text-blue-400 border border-blue-500/20 font-mono text-[10px] md:text-xs">01</div>
                      <div>
                        <h4 className="font-bold text-white mb-1">Frontend Layer</h4>
                        <p className="text-xs md:text-sm text-gray-400">Next.js 16 App Router handles the UI. Establishes a streaming connection to the API Gateway.</p>
                      </div>
                    </div>

                    <div className="w-0.5 h-6 md:h-8 bg-white/10 ml-5"></div>

                    <div className="flex items-start gap-4">
                      <div className="mt-1 p-2 rounded bg-violet-500/10 text-violet-400 border border-violet-500/20 font-mono text-[10px] md:text-xs">02</div>
                      <div>
                        <h4 className="font-bold text-white mb-1">API Gateway (Orchestrator)</h4>
                        <p className="text-xs md:text-sm text-gray-400">FastAPI service that authenticates via Supabase, validates schemas, and routes requests to inference nodes via gRPC.</p>
                      </div>
                    </div>

                    <div className="w-0.5 h-6 md:h-8 bg-white/10 ml-5"></div>

                    <div className="flex items-start gap-4">
                      <div className="mt-1 p-2 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 font-mono text-[10px] md:text-xs">03</div>
                      <div>
                        <h4 className="font-bold text-white mb-1">Inference Engine</h4>
                        <p className="text-xs md:text-sm text-gray-400">Isolated Python service running PyTorch. Models are kept in memory for hot-path execution. Returns a stream of tokens.</p>
                      </div>
                    </div>
                  </div>
               </div>
            </div>

            {/* Technical Details */}
            <div className="space-y-8">
               <div>
                 <h3 className="text-lg md:text-xl font-bold mb-4 flex items-center gap-2">
                   <Code className="w-5 h-5 text-gray-400" />
                   Interface Definition (IDL)
                 </h3>
                 <div className="bg-[#0B0F19] rounded-lg border border-white/10 p-4 md:p-5 font-mono text-[10px] md:text-xs text-gray-400 overflow-x-auto">
<pre><code className="language-protobuf">
<span className="text-purple-400">service</span> InferenceService &#123;
  <span className="text-gray-500">{"//"} Bidirectional streaming for real-time interaction</span>
  <span className="text-purple-400">rpc</span> ChatStream (stream ChatRequest) 
      <span className="text-purple-400">returns</span> (<span className="text-purple-400">stream</span> ChatResponse);
&#125;
</code></pre>
                 </div>
               </div>

               <div>
                 <h3 className="text-lg md:text-xl font-bold mb-4">Why this stack?</h3>
                 <ul className="space-y-4 text-gray-400 text-sm">
                   <li className="flex items-start gap-3">
                     <CheckCircle2 className="w-5 h-5 text-indigo-400 shrink-0" />
                     <span><strong>gRPC vs REST:</strong> Chosen for smaller payload size and strongly typed contracts between microservices, critical for high-throughput AI streams.</span>
                   </li>
                   <li className="flex items-start gap-3">
                     <CheckCircle2 className="w-5 h-5 text-indigo-400 shrink-0" />
                     <span><strong>FastAPI:</strong> Native async support allows handling thousands of concurrent connections (websockets/streams) efficiently compared to synchronous frameworks.</span>
                   </li>
                 </ul>
               </div>
            </div>

          </div>
        </div>
      </section>

      {/* Stack Grid */}
      <section id="stack" className="py-16 md:py-24">
        <div className="max-w-7xl mx-auto px-4 md:px-6">
           <h2 className="text-2xl md:text-3xl font-bold mb-8 md:mb-12">Technical Specifications</h2>
           <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 md:gap-6">
              <SpecCard 
                icon={<Box className="w-5 h-5 text-yellow-400" />}
                title="Containerization"
                specs={["Docker Compose", "Multi-stage Builds", "Isolated Networks"]}
              />
              <SpecCard 
                icon={<Globe className="w-5 h-5 text-blue-400" />}
                title="Frontend"
                specs={["Next.js 16 (App Router)", "Tailwind CSS v4", "Lucide React"]}
              />
              <SpecCard 
                icon={<Server className="w-5 h-5 text-violet-400" />}
                title="Backend Services"
                specs={["Python 3.11", "FastAPI", "gRPC / Protobuf"]}
              />
              <SpecCard 
                icon={<Database className="w-5 h-5 text-emerald-400" />}
                title="Data & Auth"
                specs={["Supabase (PostgreSQL)", "Row Level Security (RLS)", "SSR Auth"]}
              />
              <SpecCard 
                icon={<Zap className="w-5 h-5 text-orange-400" />}
                title="Performance"
                specs={["Streaming Responses", "Async I/O", "< 50ms TTFB"]}
              />
              <SpecCard 
                icon={<Shield className="w-5 h-5 text-red-400" />}
                title="Security"
                specs={["Service-to-Service Token", "Environment Isolation", "Type Safety"]}
              />
           </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-white/5 bg-[#05080F] py-8 md:py-12">
        <div className="max-w-7xl mx-auto px-4 md:px-6 flex flex-col md:flex-row justify-between items-center gap-4 md:gap-0">
             <div className="flex items-center gap-2">
                <div className="w-6 h-6 rounded bg-gradient-to-tr from-violet-600 to-indigo-600 flex items-center justify-center">
                  <Cpu className="w-3 h-3 text-white" />
                </div>
                <span className="font-bold text-md text-white">LLM Chat</span>
             </div>
             <p className="text-xs text-gray-600">
               Built by Sumit Chintanwar • {new Date().getFullYear()}
             </p>
        </div>
      </footer>
    </div>
  );
}

function SpecCard({ icon, title, specs }: { icon: React.ReactNode, title: string, specs: string[] }) {
  return (
    <div className="p-6 rounded-xl bg-white/[0.03] border border-white/5 hover:bg-white/[0.05] transition-colors">
      <div className="flex items-center gap-3 mb-4">
        {icon}
        <h3 className="font-bold text-white">{title}</h3>
      </div>
      <ul className="space-y-2">
        {specs.map((spec, i) => (
          <li key={i} className="text-sm text-gray-400 flex items-center gap-2">
            <div className="w-1 h-1 rounded-full bg-white/20" />
            {spec}
          </li>
        ))}
      </ul>
    </div>
  );
}