export function getBrandKitAssetSummary(assets: {
  logo: boolean;
  watermark: boolean;
  music: boolean;
  callToAction: boolean;
}) {
  const labels = [
    assets.logo && "Logo",
    assets.watermark && "Watermark",
    assets.music && "Music",
    assets.callToAction && "CTA",
  ].filter(Boolean);

  const summary = labels.join(" · ");
  return summary.length > 0 ? summary : "No assets set";
}
