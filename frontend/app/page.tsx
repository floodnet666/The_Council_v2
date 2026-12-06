"use client";

import { useState } from "react";
import Image from "next/image";
import ChatInterface from "@/components/ChatInterface";

export default function Home() {
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false);

  return (
    <div className="flex h-screen flex-col bg-[var(--background)] text-white font-sans selection:bg-cyan-500 selection:text-black">
      {/* Header */}
      <header className="glass-panel sticky top-0 z-50 flex items-center justify-between px-6 py-4">
        <div className="flex items-center gap-4">
          <button
            onClick={() => setIsMobileNavOpen(!isMobileNavOpen)}
            aria-label="Alternar navegação móvel"
            className="md:hidden p-2 rounded-lg text-zinc-400 hover:text-white hover:bg-[var(--color-surface-hover)] transition-colors"
          >
            <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-6 h-6">
              <path strokeLinecap="round" strokeLinejoin="round" d="M3.75 6.75h16.5M3.75 12h16.5m-16.5 5.25h16.5" />
            </svg>
          </button>
          <div className="h-10 w-10 relative">
            <Image src="/logo.png" alt="The Council Logo" fill className="object-contain" />
          </div>
          <h1 className="text-xl font-bold tracking-wider uppercase text-zinc-100">
            The Council
          </h1>
        </div>
        <div className="flex items-center gap-4">
          <span className="text-xs text-zinc-400 uppercase tracking-widest hidden sm:inline">Autonomous Analytics</span>
          <div className="h-2 w-2 rounded-full bg-zinc-300 glow-soft"></div>
        </div>
      </header>

      {/* Main Layout */}
      <main className="flex flex-1 overflow-hidden relative">
        {/* Desktop Sidebar */}
        <aside className="w-64 glass-panel border-l-0 border-y-0 flex flex-col p-4 gap-4 hidden md:flex">
          <nav className="flex flex-col gap-2">
            <button className="flex items-center gap-3 p-3 rounded-lg hover:bg-[var(--color-surface-hover)] transition-colors text-sm text-zinc-400 hover:text-zinc-100">
              <span className="w-2 h-2 rounded-full bg-zinc-400"></span>
              New Session
            </button>
            <div className="h-px bg-[var(--color-glass-border)] my-2"></div>
            <div className="text-xs text-zinc-400 uppercase tracking-wider px-2 mb-2">History</div>
            {/* History items would go here */}
          </nav>
        </aside>

        {/* Mobile Drawer */}
        {isMobileNavOpen && (
          <div className="fixed inset-0 z-40 flex md:hidden">
            <div
              className="fixed inset-0 bg-black/60 backdrop-blur-sm"
              onClick={() => setIsMobileNavOpen(false)}
            />
            <aside className="relative z-50 w-64 glass-panel h-full flex flex-col p-4 gap-4 bg-[var(--color-surface)]">
              <div className="flex justify-between items-center pb-2 border-b border-[var(--color-glass-border)]">
                <span className="text-sm font-semibold text-zinc-200">Menu</span>
                <button
                  onClick={() => setIsMobileNavOpen(false)}
                  aria-label="Fechar navegação"
                  className="p-1 text-zinc-400 hover:text-white"
                >
                  ✕
                </button>
              </div>
              <nav className="flex flex-col gap-2">
                <button
                  onClick={() => setIsMobileNavOpen(false)}
                  className="flex items-center gap-3 p-3 rounded-lg hover:bg-[var(--color-surface-hover)] transition-colors text-sm text-zinc-400 hover:text-zinc-100"
                >
                  <span className="w-2 h-2 rounded-full bg-zinc-400"></span>
                  New Session
                </button>
                <div className="h-px bg-[var(--color-glass-border)] my-2"></div>
                <div className="text-xs text-zinc-400 uppercase tracking-wider px-2 mb-2">History</div>
              </nav>
            </aside>
          </div>
        )}

        {/* Chat Area */}
        <ChatInterface />

      </main>
    </div>
  );
}

