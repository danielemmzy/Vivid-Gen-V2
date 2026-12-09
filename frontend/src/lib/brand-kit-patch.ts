export interface BrandKitPatchInput {
  name: string;
  primary_color: string | null;
  secondary_color: string | null;
  font_family: string | null;
  cta_text: string | null;
}

export function normalizeBrandKitPatch(
  input: BrandKitPatchInput,
): BrandKitPatchInput {
  return {
    name: input.name.trim(),
    primary_color: input.primary_color?.trim() || null,
    secondary_color: input.secondary_color?.trim() || null,
    font_family: input.font_family?.trim() || null,
    cta_text: input.cta_text?.trim() || null,
  };
}
