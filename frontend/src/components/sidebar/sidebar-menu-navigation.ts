/** Resolve one active sidebar destination, preferring the longest path match. */
export function getActiveSidebarUrl(path: string, urls: readonly string[]) {
  return (
    urls
      .filter((url) => path === url || path.startsWith(`${url}/`))
      .sort((left, right) => right.length - left.length)[0] ?? null
  );
}
