export type ArticleSourceIdentity = { url: string; revision: number };

export function isArticleSourceCurrent(
  reviewed: ArticleSourceIdentity | null,
  current: ArticleSourceIdentity,
): boolean {
  return (
    reviewed !== null &&
    reviewed.url === current.url &&
    reviewed.revision === current.revision
  );
}
