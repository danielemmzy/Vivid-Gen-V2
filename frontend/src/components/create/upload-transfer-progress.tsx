"use client";
/**
 * Upload transfer presentation for the approved
 * `mobile_ingest_upload_transfer_progress` frame.
 *
 * Layout recovered from
 * design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_upload_transfer_progress/code.html:
 *   percent + rate block with a conic progress ring, a bytes/parts stats strip,
 *   an 8-column chunk band, a chunk legend, and the file row.
 *
 * Every value is measured from the real upload (bytes loaded / declared size,
 * validation stage). The frame's invented transfer rate and ETA are not
 * fabricated here; the second stat reports the real stage instead.
 */
import { FileImage, FileVideo2 } from "lucide-react";
import type { DirectUploadProgress, DirectUploadStage } from "~/hooks/use-direct-upload";

const CHUNKS = 16;

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const index = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  const value = bytes / 1024 ** index;
  return `${value >= 10 || index === 0 ? Math.round(value) : value.toFixed(1)} ${units[index]}`;
}

export function UploadTransferProgress({
  fileName,
  fileKind,
  progress,
  stage,
}: {
  fileName: string;
  fileKind: "image" | "video";
  progress: DirectUploadProgress;
  stage: DirectUploadStage | null;
}) {
  const percent = Math.max(0, Math.min(100, progress.percent));
  const validating = stage === "validating";
  const doneChunks = validating ? CHUNKS : Math.round((percent / 100) * CHUNKS);
  const Icon = fileKind === "video" ? FileVideo2 : FileImage;

  return (
    <div className="studio-transfer" role="status" aria-live="polite">
      <div className="studio-transfer-head">
        <div>
          <span className="studio-transfer-label">
            {validating ? "Verifying upload" : "Transfer progress"}
          </span>
          <div className="studio-transfer-value">
            <span className="studio-transfer-percent">{percent}%</span>
            <span className="studio-transfer-rate">
              {validating ? "checking" : `${percent}% sent`}
            </span>
          </div>
        </div>
        <div
          className="studio-transfer-ring"
          style={{ ["--progress" as string]: String(percent) }}
          aria-hidden="true"
        >
          <span>
            <Icon className="size-5" />
          </span>
        </div>
      </div>

      <div className="studio-transfer-stats">
        <span>
          Sent <strong>{formatBytes(progress.loaded)}</strong>
        </span>
        <span>
          Size <strong>{formatBytes(progress.total)}</strong>
        </span>
        <span>
          Stage <strong>{validating ? "verify" : "upload"}</strong>
        </span>
      </div>

      <div>
        <div className="studio-transfer-stats" style={{ background: "transparent", padding: 0 }}>
          <span className="studio-transfer-label">Transfer parts</span>
          <span className="studio-transfer-label">
            {doneChunks} / {CHUNKS}
          </span>
        </div>
        <div
          className="studio-chunk-grid"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-label={validating ? "Verifying upload" : "Uploading file"}
        >
          {Array.from({ length: CHUNKS }, (_, index) => {
            const state =
              index < doneChunks - 1 ? "is-done" : index < doneChunks ? "is-active" : "";
            return <span key={index} className={`studio-chunk ${state}`.trim()} />;
          })}
        </div>
        <div className="studio-chunk-legend">
          <span>
            <i className="is-done" aria-hidden="true" /> sent
          </span>
          <span>
            <i className="is-active" aria-hidden="true" /> in flight
          </span>
          <span>
            <i aria-hidden="true" /> waiting
          </span>
        </div>
      </div>

      <div className="studio-transfer-file">
        <div className="studio-transfer-file-main">
          <span className="studio-transfer-file-icon">
            <Icon aria-hidden="true" className="size-[18px]" />
          </span>
          <span className="studio-transfer-file-name">{fileName}</span>
        </div>
        <span className="studio-param-label">{formatBytes(progress.total)}</span>
      </div>
    </div>
  );
}
