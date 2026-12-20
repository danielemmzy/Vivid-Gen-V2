"use client";

import { useState } from "react";
import { ImageIcon, Wand2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { startPlanJob } from "~/actions/director";
import { createCharacter, createProject } from "~/actions/projects";
import { FileDropInput } from "~/components/file-drop-input";
import { UploadTransferProgress } from "~/components/create/upload-transfer-progress";
import { useDirectUpload } from "~/hooks/use-direct-upload";
import {
  beginIdempotentAction,
  completeIdempotentAction,
} from "~/lib/idempotency-key";

const DURATIONS = [15, 30, 45, 60, 90, 120];
const ASPECTS = ["16:9", "9:16", "1:1", "4:5"];

/** Image-led projects deliberately enter the same plan review/editor as text, URL and PPTX projects. */
export function ImageToVideoForm() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [prompt, setPrompt] = useState("");
  const [duration, setDuration] = useState(30);
  const [resolution, setResolution] = useState("720p");
  const [aspectRatio, setAspectRatio] = useState("16:9");
  const [submitting, setSubmitting] = useState(false);
  const { upload, uploading, progress, stage } = useDirectUpload();

  async function onSubmit() {
    if (!file) {
      toast.error("Upload a source image first.");
      return;
    }
    if (!prompt.trim()) {
      toast.error(
        "Describe the story or motion you want to create from this image.",
      );
      return;
    }
    setSubmitting(true);
    let projectId: string;
    let referenceName: string;
    let imageKey: string;
    try {
      imageKey = await upload(file, "imageToVideoSource");
      const cleanName = file.name
        .replace(/\.[^.]+$/, "")
        .replace(/[_-]+/g, " ")
        .trim();
      const projectInput = {
        title: prompt.trim().slice(0, 80) || cleanName || "Image-led movie",
        description: `Image-led production · ${file.name}`,
        aspect_ratio: aspectRatio,
        resolution,
      };
      const idempotencyScope = "projects:create:image-to-video";
      const idempotencyKey = await beginIdempotentAction(
        idempotencyScope,
        projectInput,
      );
      const project = await createProject({ ...projectInput, idempotencyKey });
      completeIdempotentAction(idempotencyScope, idempotencyKey);
      projectId = project.id;
      // The uploaded image becomes an explicit character/visual reference, rather than
      // being submitted directly to a one-shot generator and bypassing the editor.
      referenceName = cleanName.slice(0, 60) || "Visual reference";
      await createCharacter(project.id, {
        name: referenceName,
        description: `Primary visual reference from uploaded image ${file.name}. Preserve its relevant identity, palette, wardrobe and environment where appropriate.`,
        reference_s3_keys: [imageKey],
      });
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Could not create the image-led storyboard.",
      );
      setSubmitting(false);
      return;
    }
    // The Director runs in the ARQ worker, so this returns as soon as the job
    // is queued and the project screen narrates the wait honestly.
    const planning = await startPlanJob(projectId, {
      prompt: `${prompt.trim()}\n\nUse the uploaded image as the primary visual reference. Use the saved character named ${referenceName} and its image reference for scenes where it fits. Build a coherent multi-shot sequence; do not simply repeat the same composition. Preserve relevant identity, wardrobe, palette and environment while varying framing and camera movement. The user will review and edit the storyboard before generation.`,
      project_type: "image_to_video",
      duration_seconds: duration,
      aspect_ratio: aspectRatio,
      resolution,
      quality_mode: "balanced",
      style: "cinematic",
      source_facts: `Uploaded visual reference: ${file.name}. Reference asset key: ${imageKey}. Use the saved character reference for visual continuity; do not invent factual claims about the image beyond visible details.`,
    });
    if (!planning.ok) toast.error(planning.message);
    router.push(`/projects/${projectId}`);
  }

  const busy = submitting || uploading;
  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault();
        void onSubmit();
      }}
    >
      <div className="studio-studio-grid">
        <div className="studio-studio-main">
          <section className="studio-card">
            <div className="studio-card-head">
              <h2 className="studio-card-title">
                <ImageIcon aria-hidden="true" className="size-[18px]" />
                Source image
                <span className="studio-card-badge">reference</span>
              </h2>
            </div>
            <FileDropInput
              accept="image/png,image/jpeg,image/webp"
              label="Drop a JPG, PNG or WebP image, or click to browse"
              preview="image"
              onFile={setFile}
              disabled={busy}
            />
            {uploading && progress ? (
              <UploadTransferProgress
                fileName={file?.name ?? "reference image"}
                fileKind="image"
                progress={progress}
                stage={stage}
              />
            ) : null}
            <p className="studio-card-sub">
              Your image becomes a saved reference for the storyboard. You can edit
              scenes, narration, captions, sound and branding before you approve
              production.
            </p>
          </section>

          <section className="studio-card">
            <div className="studio-card-head">
              <h2 className="studio-card-title">
                <Wand2 aria-hidden="true" className="size-[18px]" />
                Motion brief
                <span className="studio-card-badge">director</span>
              </h2>
              <div className="studio-inline-actions">
                <button
                  type="button"
                  onClick={() => setPrompt("")}
                  className="studio-inline-btn is-danger"
                  disabled={!prompt || busy}
                >
                  Clear
                </button>
              </div>
            </div>
            <div className="studio-field">
              <label htmlFor="i2v-prompt" className="sr-only">
                Motion brief
              </label>
              <textarea
                id="i2v-prompt"
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                placeholder="Describe the story and movement: a slow cinematic push-in, then reveal the city skyline as the character turns toward the sunrise…"
                rows={6}
                maxLength={5000}
                disabled={busy}
              />
              <div className="studio-field-meta">
                <span>Include subject, motion, setting, tone and ending</span>
                <span>{prompt.length.toLocaleString()} / 5,000</span>
              </div>
            </div>
          </section>
        </div>

        <aside className="studio-studio-aside">
          <section className="studio-card is-tight">
            <div className="studio-card-head">
              <h2 className="studio-card-title">Output</h2>
              <span className="studio-card-badge">{resolution}</span>
            </div>
            <div className="studio-field">
              <label htmlFor="i2v-duration" className="studio-param-label">
                Finished movie
              </label>
              <select
                id="i2v-duration"
                value={duration}
                disabled={busy}
                onChange={(event) => setDuration(Number(event.target.value))}
              >
                {DURATIONS.map((value) => (
                  <option key={value} value={value}>
                    {value} seconds
                  </option>
                ))}
              </select>
              <span className="studio-field-note">
                The planner creates multiple editable scenes to reach the target
                timeline.
              </span>
            </div>
            <div>
              <span className="studio-param-label">Aspect ratio</span>
              <div className="studio-option-grid">
                {ASPECTS.map((value) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={aspectRatio === value}
                    disabled={busy}
                    onClick={() => setAspectRatio(value)}
                    className={`studio-option${aspectRatio === value ? " is-active" : ""}`}
                  >
                    <span className="studio-option-label">{value}</span>
                    <span className="studio-option-note">
                      {value === "9:16"
                        ? "vertical"
                        : value === "1:1"
                          ? "square"
                          : value === "4:5"
                            ? "portrait"
                            : "landscape"}
                    </span>
                  </button>
                ))}
              </div>
            </div>
            <div>
              <span className="studio-param-label">Resolution</span>
              <div className="studio-option-grid">
                {["420p", "720p"].map((value) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={resolution === value}
                    disabled={busy}
                    onClick={() => setResolution(value)}
                    className={`studio-option${resolution === value ? " is-active" : ""}`}
                  >
                    <span className="studio-option-label">{value}</span>
                    <span className="studio-option-note">
                      {value === "420p" ? "economy" : "hd"}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </section>

          <div className="studio-submit-row">
            <p className="studio-submit-note">
              No video generation starts here. Review the shared storyboard and
              estimate, then approve shots and start production from the project
              workspace.
            </p>
            <button type="submit" disabled={busy} className="studio-generate-btn">
              <Wand2 aria-hidden="true" className="size-[18px]" />
              {uploading ? "Uploading…" : submitting ? "Starting…" : "Create storyboard"}
            </button>
          </div>
        </aside>
      </div>
    </form>
  );
}
