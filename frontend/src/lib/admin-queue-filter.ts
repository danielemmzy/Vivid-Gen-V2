export function matchesAdminQueueSearch(
  query: string,
  ...fields: Array<string | null | undefined>
): boolean {
  const normalized = query.trim().toLocaleLowerCase();
  if (!normalized) return true;
  return fields.some((field) =>
    field?.toLocaleLowerCase().includes(normalized),
  );
}
