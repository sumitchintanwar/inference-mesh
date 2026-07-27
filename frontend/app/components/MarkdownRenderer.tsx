"use client";

import React from 'react';
import ReactMarkdown from 'react-markdown';
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter';
import { vscDarkPlus } from 'react-syntax-highlighter/dist/esm/styles/prism';

interface MarkdownRendererProps {
  content: string;
}

export function MarkdownRenderer({ content }: MarkdownRendererProps) {
  return (
    <div className="prose prose-sm md:prose-base prose-slate dark:prose-invert max-w-none leading-relaxed break-words">
      <ReactMarkdown
        components={{
          a: ({ children, href }) => (
            <a href={href} className="text-blue-500 hover:underline break-all" target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ),
          code: ({ className, children, ...props }) => {
            const isInline = !className; 
            const match = /language-(\w+)/.exec(className || '');
            
            if (isInline || !match) {
               return (
                  <code {...props} className="bg-gray-100 dark:bg-[#2f2f2f] rounded px-1.5 py-0.5 text-xs md:text-sm font-mono text-gray-900 dark:text-gray-100 break-words border border-gray-200 dark:border-gray-700">
                    {children}
                  </code>
               );
            }
            
            return (
               <div className="overflow-hidden rounded-lg my-4 border border-gray-200 dark:border-gray-800 shadow-sm monochrome-code bg-gray-50 dark:bg-[#111]">
                 <div className="flex items-center px-4 py-2 bg-gray-100 dark:bg-[#151515] border-b border-gray-200 dark:border-gray-800">
                   <span className="text-[10px] uppercase tracking-wider font-semibold text-gray-500">{match[1]}</span>
                 </div>
                 <SyntaxHighlighter
                   style={vscDarkPlus}
                   language={match[1]}
                   PreTag="div"
                   customStyle={{ margin: 0, padding: '1rem', background: 'transparent', fontSize: '12px' }}
                 >
                   {String(children).replace(/\n$/, '')}
                 </SyntaxHighlighter>
               </div>
            );
          },
          ul: ({ children }) => <ul className="list-disc pl-4 md:pl-5 my-2 space-y-1">{children}</ul>,
          ol: ({ children }) => <ol className="list-decimal pl-4 md:pl-5 my-2 space-y-1">{children}</ol>,
          li: ({ children }) => <li className="pl-1">{children}</li>,
          p: ({ children }) => <p className="mb-2 last:mb-0">{children}</p>,
          h1: ({ children }) => <h1 className="text-xl md:text-2xl font-bold mt-4 mb-2">{children}</h1>,
          h2: ({ children }) => <h2 className="text-lg md:text-xl font-bold mt-3 mb-2">{children}</h2>,
          h3: ({ children }) => <h3 className="text-base md:text-lg font-bold mt-2 mb-1">{children}</h3>,
          blockquote: ({ children }) => <blockquote className="border-l-4 border-gray-300 pl-3 md:pl-4 italic my-2 text-gray-600 dark:text-gray-400">{children}</blockquote>,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
