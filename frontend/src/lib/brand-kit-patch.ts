export interface BrandKitPatchInput {
  name: string;
  primary_color: string | null;
  secondary_color: string | null;
  font_family: string | null;
  cta_text: string | null;
}

export function normalizeBrandKitCreate(input: {
  name: string;
  primary_color?: string;
  secondary_color?: string;
  font_family?: string;
  cta_text?: string;
}) {
  const optionalText = (value?: string) => {
    const trimmed = value?.trim();
    return trimmed || undefined;
  };
  const primaryColor = optionalText(input.primary_color);
  const secondaryColor = optionalText(input.secondary_color);
  const fontFamily = optionalText(input.font_family);
  const ctaText = optionalText(input.cta_text);

  return {
    name: input.name.trim(),
    ...(primaryColor && { primary_color: primaryColor }),
    ...(secondaryColor && { secondary_color: secondaryColor }),
    ...(fontFamily && { font_family: fontFamily }),
    ...(ctaText && { cta_text: ctaText }),
  };
}

export function normalizeBrandKitPatch(
  input: BrandKitPatchInput,
): BrandKitPatchInput {
  const nullableTrimmed = (value: string | null) => {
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
  };
}
