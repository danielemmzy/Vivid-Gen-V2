"use client";

import { Pencil, Plus, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import {
  createBrandKit,
  deleteBrandKit,
  updateBrandKit,
  type BrandKit,
} from "~/actions/brand-kits";
import { FileDropInput } from "~/components/file-drop-input";
import { Button } from "~/components/ui/button";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "~/components/ui/alert-dialog";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "~/components/ui/dialog";
import { Input } from "~/components/ui/input";
import { DirectUploadStatus } from "~/components/create/direct-upload-status";
import { useDirectUpload } from "~/hooks/use-direct-upload";
import { getBrandKitAssetSummary } from "~/lib/brand-kit-display";
import { validateBrandKitName } from "~/lib/brand-kit-patch";

export function BrandKitsList({
  brandKits,
  planKey,
}: {
  brandKits: BrandKit[];
  planKey: string;
}) {
  const [kits, setKits] = useState(brandKits);
  const [deleteTarget, setDeleteTarget] = useState<BrandKit | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const deleteLock = useRef(false);
  const isFreePlan = planKey === "free";

  async function onDelete(id: string) {
    if (deleteLock.current) return;
    deleteLock.current = true;
    setDeletingId(id);
    try {
      await deleteBrandKit(id);
      setKits((current) => current.filter((kit) => kit.id !== id));
      setDeleteTarget(null);
      toast.success("Brand kit deleted.");
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't delete that brand kit.",
      );
    } finally {
      deleteLock.current = false;
      setDeletingId(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <NewBrandKitDialog
          isFreePlan={isFreePlan}
          atLimit={kits.length >= 1}
          onCreated={(kit) => setKits((k) => [kit, ...k])}
        />
      </div>

      {kits.length === 0 ? (
        <div className="text-muted-foreground rounded-xl border py-16 text-center text-sm">
          No brand kits yet. Create one, then select it when a workflow&apos;s
          plan has branding enabled.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {kits.map((kit) => (
            <div
              key={kit.id}
              className="flex items-center gap-3 rounded-xl border p-4"
            >
              {kit.logo_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={kit.logo_url}
                  alt=""
                  className="bg-muted size-12 rounded-lg object-contain"
                />
              ) : (
                <div
                  className="bg-muted size-12 rounded-lg"
                  style={{ backgroundColor: kit.primary_color ?? undefined }}
                />
              )}
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{kit.name}</p>
                <p className="text-muted-foreground text-xs">
                  {getBrandKitAssetSummary({
                    logo: Boolean(kit.logo_url),
                    watermark: Boolean(kit.watermark_url),
                    music: Boolean(kit.default_music_url),
                    callToAction: Boolean(kit.cta_text),
                  })}
                </p>
                {(kit.primary_color !== null ||
                  kit.secondary_color !== null) && (
                  <div
                    className="mt-2 flex flex-wrap gap-2"
                    aria-label="Brand colors"
                  >
                    {[kit.primary_color, kit.secondary_color]
                      .filter((color): color is string => Boolean(color))
                      .map((color, index) => (
                        <span
                          key={`${index}-${color}`}
                          className="inline-flex items-center gap-1.5 text-[11px]"
                        >
                          <span
                            aria-hidden="true"
                            className="size-3 rounded-full border"
                            style={{ backgroundColor: color }}
                          />
                          <span className="text-muted-foreground font-mono">
                            {color}
                          </span>
                        </span>
                      ))}
                  </div>
                )}
                {(kit.font_family !== null || kit.cta_text !== null) && (
                  <p className="text-muted-foreground mt-1 truncate text-[11px]">
                    {kit.font_family ? `Font: ${kit.font_family}` : null}
                    {kit.font_family && kit.cta_text ? " · " : null}
                    {kit.cta_text ? `CTA: ${kit.cta_text}` : null}
                  </p>
                )}
              </div>
              <EditBrandKitDialog
                kit={kit}
                onUpdated={(updated) =>
                  setKits((current) =>
                    current.map((item) =>
                      item.id === updated.id ? updated : item,
                    ),
                  )
                }
              />
              <Button
                size="icon"
                variant="ghost"
                onClick={() => setDeleteTarget(kit)}
                disabled={deletingId !== null}
                aria-label={`Delete ${kit.name}`}
              >
                <Trash2 className="text-muted-foreground size-4" />
              </Button>
            </div>
          ))}
        </div>
      )}

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open && deletingId === null) setDeleteTarget(null);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {deleteTarget?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              This removes the saved brand kit from your account. You cannot
              undo this from the page.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deletingId !== null}>
              Keep kit
            </AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={deletingId !== null}
              onClick={(event) => {
                event.preventDefault();
                if (deleteTarget) void onDelete(deleteTarget.id);
              }}
            >
              {deletingId ? "Deleting…" : "Delete kit"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <p className="text-muted-foreground text-xs">
        {isFreePlan
          ? "Free includes one basic brand kit with a logo, watermark, colors, font, and CTA. Background music and other advanced brand options require a paid plan."
          : "A brand kit can be selected when a production plan has branding enabled. Additional kits need a priced approval flow that is not available yet."}
      </p>
    </div>
  );
}

function EditBrandKitDialog({
  kit,
  onUpdated,
}: {
  kit: BrandKit;
  onUpdated: (kit: BrandKit) => void;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(kit.name);
  const [primaryColor, setPrimaryColor] = useState(kit.primary_color ?? "");
  const [secondaryColor, setSecondaryColor] = useState(
    kit.secondary_color ?? "",
  );
  const [fontFamily, setFontFamily] = useState(kit.font_family ?? "");
  const [ctaText, setCtaText] = useState(kit.cta_text ?? "");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const saveLock = useRef(false);

  function openEditor(nextOpen: boolean) {
    if (!nextOpen && saveLock.current) return;
    if (nextOpen) {
      setName(kit.name);
      setPrimaryColor(kit.primary_color ?? "");
      setSecondaryColor(kit.secondary_color ?? "");
      setFontFamily(kit.font_family ?? "");
      setCtaText(kit.cta_text ?? "");
      setFormError(null);
      setNameError(null);
    }
    setOpen(nextOpen);
  }

  async function onSave() {
    if (saveLock.current) return;
    const nameError = validateBrandKitName(name);
    if (nameError) {
      setNameError(nameError);
      nameInputRef.current?.focus();
      return;
    }
    saveLock.current = true;
    setSaving(true);
    setFormError(null);
    setNameError(null);
    try {
      const updated = await updateBrandKit(kit.id, {
        name: name.trim(),
        primary_color: primaryColor.trim() || null,
        secondary_color: secondaryColor.trim() || null,
        font_family: fontFamily.trim() || null,
        cta_text: ctaText.trim() || null,
      });
      onUpdated(updated);
      setOpen(false);
      toast.success("Brand kit updated.");
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Couldn't update that brand kit.",
      );
      toast.error(
        err instanceof Error ? err.message : "Couldn't update that brand kit.",
      );
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={openEditor}>
      <DialogTrigger asChild>
        <Button size="icon" variant="ghost" aria-label={`Edit ${kit.name}`}>
          <Pencil className="text-muted-foreground size-4" />
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit brand kit</DialogTitle>
        </DialogHeader>
        <div className="max-h-[70vh] space-y-3 overflow-y-auto pr-1">
          {formError ? (
            <p role="alert" className="text-destructive text-sm">
              {formError}
            </p>
          ) : null}
          <label className="block space-y-1.5 text-sm">
            <span>Name</span>
            <Input
              ref={nameInputRef}
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                setNameError(null);
                setFormError(null);
              }}
              maxLength={120}
              required
              aria-invalid={nameError !== null}
              aria-describedby={
                nameError ? "brand-kit-edit-name-error" : undefined
              }
            />
            {nameError ? (
              <span
                id="brand-kit-edit-name-error"
                role="alert"
                className="text-destructive text-xs"
              >
                {nameError}
              </span>
            ) : null}
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block space-y-1.5 text-sm">
              <span>Primary color</span>
              <Input
                value={primaryColor}
                onChange={(event) => setPrimaryColor(event.target.value)}
                placeholder="#FFAA00"
                maxLength={16}
              />
            </label>
            <label className="block space-y-1.5 text-sm">
              <span>Secondary color</span>
              <Input
                value={secondaryColor}
                onChange={(event) => setSecondaryColor(event.target.value)}
                placeholder="#222222"
                maxLength={16}
              />
            </label>
          </div>
          <label className="block space-y-1.5 text-sm">
            <span>Caption font</span>
            <Input
              value={fontFamily}
              onChange={(event) => setFontFamily(event.target.value)}
              maxLength={120}
            />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span>Call to action text</span>
            <Input
              value={ctaText}
              onChange={(event) => setCtaText(event.target.value)}
              maxLength={200}
            />
          </label>
          <p className="text-muted-foreground text-xs">
            You can edit these saved details here. Replacing a logo, watermark,
            or music file is not available yet.
          </p>
        </div>
        <DialogFooter>
          <Button onClick={() => void onSave()} disabled={saving}>
            {saving ? "Saving…" : "Save changes"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function NewBrandKitDialog({
  onCreated,
  isFreePlan,
  atLimit,
}: {
  onCreated: (kit: BrandKit) => void;
  isFreePlan: boolean;
  atLimit: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [logo, setLogo] = useState<File | null>(null);
  const [watermark, setWatermark] = useState<File | null>(null);
  const [music, setMusic] = useState<File | null>(null);
  const [primaryColor, setPrimaryColor] = useState("");
  const [secondaryColor, setSecondaryColor] = useState("");
  const [fontFamily, setFontFamily] = useState("");
  const [ctaText, setCtaText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const submitLock = useRef(false);
  const { upload, uploading, progress, stage } = useDirectUpload();

  async function onCreate() {
    if (submitLock.current) return;
    const nameError = validateBrandKitName(name);
    if (nameError) {
      setNameError(nameError);
      nameInputRef.current?.focus();
      return;
    }
    submitLock.current = true;
    setSubmitting(true);
    setFormError(null);
    setNameError(null);
    try {
      const logo_s3_key = logo ? await upload(logo, "brandKitLogo") : undefined;
      const watermark_s3_key = watermark
        ? await upload(watermark, "brandKitWatermark")
        : undefined;
      const default_music_s3_key = music
        ? await upload(music, "brandKitMusic")
        : undefined;
      const kit = await createBrandKit({
        name,
        logo_s3_key,
        watermark_s3_key,
        default_music_s3_key,
        primary_color: primaryColor || undefined,
        secondary_color: secondaryColor || undefined,
        font_family: fontFamily || undefined,
        cta_text: ctaText || undefined,
      });
      onCreated(kit);
      setOpen(false);
      setName("");
      setLogo(null);
      setWatermark(null);
      setMusic(null);
      setPrimaryColor("");
      setSecondaryColor("");
      setFontFamily("");
      setCtaText("");
      setFormError(null);
      setNameError(null);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Couldn't create that brand kit.",
      );
      toast.error(
        err instanceof Error ? err.message : "Couldn't create that brand kit.",
      );
    } finally {
      submitLock.current = false;
      setSubmitting(false);
    }
  }

  const busy = submitting || uploading;

  function openCreator(nextOpen: boolean) {
    if (!nextOpen && (busy || submitLock.current)) return;
    setOpen(nextOpen);
    if (nextOpen) {
      setFormError(null);
      setNameError(null);
    }
  }

  return (
    <Dialog open={open} onOpenChange={openCreator}>
      <DialogTrigger asChild>
        <Button size="sm" disabled={atLimit}>
          <Plus className="size-4" />
          {atLimit
            ? isFreePlan
              ? "Free kit already created"
              : "Additional kit unavailable"
            : "New brand kit"}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New brand kit</DialogTitle>
        </DialogHeader>
        <div className="max-h-[70vh] space-y-3 overflow-y-auto pr-1">
          {formError ? (
            <p role="alert" className="text-destructive text-sm">
              {formError}
            </p>
          ) : null}
          <label className="block space-y-1.5 text-sm">
            <span>Brand kit name</span>
            <Input
              ref={nameInputRef}
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setNameError(null);
                setFormError(null);
              }}
              placeholder="e.g. Studio identity"
              maxLength={120}
              required
              aria-invalid={nameError !== null}
              aria-describedby={
                nameError ? "brand-kit-create-name-error" : undefined
              }
            />
            {nameError ? (
              <span
                id="brand-kit-create-name-error"
                role="alert"
                className="text-destructive text-xs"
              >
                {nameError}
              </span>
            ) : null}
          </label>
          <FileDropInput
            accept="image/*"
            label="Logo (optional)"
            preview="image"
            onFile={setLogo}
            disabled={busy}
          />
          {/* gap-closure: watermark_s3_key was accepted by the API from
              the start but this form never collected it. Now rendered
              opposite the logo — see render_manifest_builder.py. */}
          <FileDropInput
            accept="image/*"
            label="Watermark (optional, rendered opposite the logo)"
            preview="image"
            onFile={setWatermark}
            disabled={busy}
          />
          {!isFreePlan && (
            <FileDropInput
              accept="audio/*"
              label="Default background music (optional)"
              preview="audio"
              onFile={setMusic}
              disabled={busy}
            />
          )}
          <div className="flex gap-2">
            <Input
              value={primaryColor}
              onChange={(e) => setPrimaryColor(e.target.value)}
              placeholder="Primary color, e.g. #FFAA00"
              maxLength={16}
            />
            <Input
              value={secondaryColor}
              onChange={(e) => setSecondaryColor(e.target.value)}
              placeholder="Secondary color"
              maxLength={16}
            />
          </div>
          <Input
            value={fontFamily}
            onChange={(e) => setFontFamily(e.target.value)}
            placeholder="Caption font (optional), e.g. Arial"
            maxLength={120}
          />
          <Input
            value={ctaText}
            onChange={(e) => setCtaText(e.target.value)}
            placeholder="CTA text shown at the end (optional)"
            maxLength={200}
          />
        </div>
        <DirectUploadStatus progress={progress} stage={stage} />
        <DialogFooter>
          <Button onClick={() => void onCreate()} disabled={busy}>
            {uploading
              ? "Uploading\u2026"
              : submitting
                ? "Creating\u2026"
                : "Create brand kit"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
