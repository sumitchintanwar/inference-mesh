"use client";

import { useReactMediaRecorder } from "react-media-recorder";
import { Mic, StopCircle } from "lucide-react";
import { useEffect, useState } from "react";

interface AudioRecorderProps {
    onStop: (blobUrl: string, blob: Blob) => void;
    disabled: boolean;
    onStatusChange: (status: string) => void;
}

export default function AudioRecorder({ onStop, disabled, onStatusChange }: AudioRecorderProps) {
    const { status, startRecording, stopRecording } = useReactMediaRecorder({
        audio: true,
        onStop: (blobUrl, blob) => onStop(blobUrl, blob),
    });

    const [recordingTime, setRecordingTime] = useState(0);

    const handleStart = () => {
        setRecordingTime(0);
        startRecording();
    };

    // Propagate status up to parent
    useEffect(() => {
        onStatusChange(status);
    }, [status, onStatusChange]);

    // Timer Logic
    useEffect(() => {
        let interval: NodeJS.Timeout;
        if (status === "recording") {
            interval = setInterval(() => {
                setRecordingTime((prev) => prev + 1);
            }, 1000);
        }
        return () => clearInterval(interval);
    }, [status]);

    const formatDuration = (seconds: number) => {
        const mins = Math.floor(seconds / 60);
        const secs = seconds % 60;
        return `${mins}:${secs.toString().padStart(2, '0')}`;
    };

    if (status === "recording") {
        return (
            <div className="flex items-center gap-2 bg-red-50 rounded-full pr-3 md:pr-4 pl-1 py-1 transition-all animate-in slide-in-from-left-2">
                <button
                    onClick={stopRecording}
                    className="p-2 rounded-full bg-red-500 text-white hover:bg-red-600 shadow-md transition-all active:scale-95"
                    title="Stop and Transcribe"
                >
                    <StopCircle className="w-4 h-4 md:w-5 md:h-5 fill-current" />
                </button>
                <span className="text-[10px] md:text-xs font-mono font-medium text-red-500 min-w-[3ch]">
                    {formatDuration(recordingTime)}
                </span>
            </div>
        );
    }

    return (
        <button
            onClick={handleStart}
            disabled={disabled}
            className="p-2 md:p-3 rounded-full hover:bg-indigo-50 text-slate-500 hover:text-indigo-600 transition-all active:scale-95"
            title="Record audio"
        >
            <Mic className="w-5 h-5" />
        </button>
    );
}
