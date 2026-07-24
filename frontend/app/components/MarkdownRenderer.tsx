"use client";

import React from 'react';
import ReactMarkdown from 'react-markdown';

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
            
            if (isInline) {
               return (
                  <code {...props} className="bg-gray-200 dark:bg-gray-700 rounded px-1 py-0.5 text-xs md:text-sm font-mono text-pink-600 dark:text-pink-400 break-words">
                    {children}
                  </code>
               );
            }
            
            return (
               <div className="overflow-x-auto rounded-md bg-gray-900 text-gray-100 p-3 md:p-4 my-2 md:my-3">
                  <code {...props} className="font-mono text-[10px] md:text-xs whitespace-pre">
                    {children}
                  </code>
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
