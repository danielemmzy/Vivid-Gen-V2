"use client";

import { Pencil } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { updateProject } from "~/actions/projects";
import { Button } from "~/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "~/components/ui/dialog";
import { Input } from "~/components/ui/input";
import { Textarea } from "~/components/ui/textarea";

/**
 * Rename a project and edit its description.
 *
 * Before this existed a project could only be named in the "New project"
 * dialog, so a typo was permanent. The form is reset from the current server
 * values each time it opens, so a poll that refreshed the title while the
 * dialog was closed never leaves stale text behind.
 */
export function RenameProjectDialog({
  projectId,
  title: initialTitle,
  description: initialDescription,
}: {
  projectId: string;
  title: string;
  description: string | null;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState(initialTitle);
  const [description, setDescription] = useState(initialDescription ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function onOpenChange(next: boolean) {
    setOpen(next);
    if (next) {
      setTitle(initialTitle);
      setDescription(initialDescription ?? "");
      setError(null);
    }
  }

  async function onSave() {
    const trimmedTitle = title.trim();
    if (!trimmedTitle) {
      setError("Give the project a title.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await updateProject(projectId, {
        title: trimmedTitle,
        // An emptied textarea removes the description instead of storing "".
        description: description.trim() || null,
      });
      setOpen(false);
      toast.success("Project updated");
      router.refresh();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Couldn't update the project.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Rename project"
          title="Rename project"
        >
          <Pencil aria-hidden="true" className="size-4" />
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Rename project</DialogTitle>
          <DialogDescription>
            Changing the title or description does not affect generated shots
            or renders.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1">
            <label className="text-sm font-medium" htmlFor="project-title">
              Title
            </label>
            <Input
              id="project-title"
              value={title}
              maxLength={200}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="space-y-1">
            <label
              className="text-sm font-medium"
              htmlFor="project-description"
            >
              Description
            </label>
            <Textarea
              id="project-description"
              value={description}
              maxLength={2000}
              rows={3}
              placeholder="Optional description"
              onChange={(event) => setDescription(event.target.value)}
            />
          </div>
          {error ? (
            <p role="alert" className="text-destructive text-sm">
              {error}
            </p>
          ) : null}
        </div>
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => setOpen(false)}
            disabled={submitting}
          >
            Cancel
          </Button>
          <Button type="button" onClick={() => void onSave()} disabled={submitting}>
            {submitting ? "Saving…" : "Save changes"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
