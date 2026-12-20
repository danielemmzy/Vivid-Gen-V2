export interface BrandKitPatchInput {
  name: string;
  primary_color: string | null;
  secondary_color: string | null;
  font_family: string | null;
  cta_text: string | null;
  /**
   * Caption style name consumed by the renderer. The backend accepts any string
   * (default `minimal`), so this is a free-form field, never a fabricated
   * enumeration of "supported" styles.
   */
  caption_style?: string | null;
}

export function validateBrandKitName(name: string): string | null {
  return name.trim() ? null : "Enter a name for this brand kit.";
}

export function normalizeBrandKitPatch(
  input: BrandKitPatchInput,
): BrandKitPatchInput {
  const nullableTrimmed = (value: string | null | undefined) => {
    const trimmed = value?.trim();
    if (!trimmed) return null;
    return trimmed;
  };

  return {
    name: input.name.trim(),
    primary_color: nullableTrimmed(input.primary_color),
    secondary_color: nullableTrimmed(input.secondary_color),
    font_family: nullableTrimmed(input.font_family),
    cta_text: nullableTrimmed(input.cta_text),
    ...(input.caption_style === undefined
      ? {}
      : { caption_style: nullableTrimmed(input.caption_style) ?? "minimal" }),
  };
}
