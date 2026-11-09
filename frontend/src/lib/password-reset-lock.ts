type ResetLockTransaction = {
  $queryRaw<T>(query: TemplateStringsArray, ...values: unknown[]): Promise<T>;
};

type ResetLockDatabase = {
  $transaction<T>(callback: (transaction: ResetLockTransaction) => Promise<T>): Promise<T>;
};

/**
 * Serializes reset attempts for one token across application instances.
 * PostgreSQL releases this transaction-scoped advisory lock automatically.
 */
export async function withPasswordResetTokenLock<T>(
  database: ResetLockDatabase,
  token: string,
  onLocked: () => Promise<T>,
  onBusy: () => T,
): Promise<T> {
  return database.$transaction(async (transaction) => {
    const rows = await transaction.$queryRaw<{ locked: boolean }[]>`
      SELECT pg_try_advisory_xact_lock(hashtext(${token})) AS locked
    `;
    if (!rows[0]?.locked) {
      return onBusy();
    }
    return onLocked();
  });
}
