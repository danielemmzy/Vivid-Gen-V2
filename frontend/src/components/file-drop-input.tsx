"use client";

import { UploadCloud, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cn } from "~/lib/utils";

export function FileDropInput({
  accept,
  label,
  onFile,
  preview,
  disabled = false,
}: {
  accept: string;
  label: string;
  onFile: (file: File | null) => void;
  /** "image" shows a thumbnail preview; "video"/"audio" show the file name only. */
  preview?: "image" | "video" | "audio";
  disabled?: boolean;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const previewUrlRef = useRef<string | null>(null);

  useEffect(
    () => () => {
      if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    },
    [],
  );

  function handleFile(file: File | null) {
    if (disabled) return;
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    previewUrlRef.current = file ? URL.createObjectURL(file) : null;
    setFileName(file?.name ?? null);
    setPreviewUrl(previewUrlRef.current);
    onFile(file);
  }

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        if (disabled) return;
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        if (disabled) return;
        const file = e.dataTransfer.files?.[0];
        if (file) handleFile(file);
      }}
      role="group"
      aria-label={label}
      className={cn(
        "border-border hover:border-foreground/30 flex min-h-32 flex-col items-center justify-center gap-3 rounded-lg border border-dashed p-4 text-center transition-colors",
        dragOver && "border-foreground/50 bg-muted",
        disabled && "hover:border-border cursor-not-allowed opacity-60",
      )}
    >
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        disabled={disabled}
        tabIndex={-1}
        aria-label={label}
        className="sr-only"
        onChange={(e) => {
          handleFile(e.target.files?.[0] ?? null);
          // Keep same-file reselection available after removing a selection.
          e.currentTarget.value = "";
        }}
      />
      {previewUrl && preview === "image" ? (
        <div className="flex flex-col items-center gap-2">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={previewUrl}
            alt=""
            className="max-h-40 rounded-md object-contain"
          />
          <p className="text-muted-foreground max-w-full truncate text-xs">
            {fileName}
          </p>
        </div>
      ) : fileName ? (
        <p className="max-w-full truncate text-sm">{fileName}</p>
      ) : (
        <div className="flex flex-col items-center gap-2">
          <UploadCloud
            aria-hidden="true"
            className="text-muted-foreground size-5"
          />
          <p className="text-muted-foreground text-xs">
            Drop a file here or choose one
          </p>
        </div>
      )}
      <div className="flex flex-wrap justify-center gap-2">
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          disabled={disabled}
          className="border-input bg-background hover:bg-accent hover:text-accent-foreground focus-visible:ring-ring inline-flex min-h-11 items-center justify-center rounded-md border px-3 text-sm font-medium shadow-xs transition-colors focus-visible:ring-2 focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50"
        >
          {fileName
            ? `Change ${label.toLowerCase()}`
            : `Choose ${label.toLowerCase()}`}
        </button>
        {fileName ? (
          <button
            type="button"
            onClick={() => handleFile(null)}
            disabled={disabled}
            className="border-input bg-background hover:bg-accent hover:text-accent-foreground focus-visible:ring-ring inline-flex min-h-11 items-center justify-center gap-1.5 rounded-md border px-3 text-sm font-medium shadow-xs transition-colors focus-visible:ring-2 focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50"
          >
            <X aria-hidden="true" className="size-4" />
            Remove file
          </button>
        ) : null}
      </div>
    </div>
  );
}
