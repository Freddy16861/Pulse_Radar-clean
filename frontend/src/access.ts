// Only the separate public gateway injects this marker; the API enforces permissions independently.
export const READ_ONLY = document.querySelector('meta[name="pulseradar-access"]')?.getAttribute('content') === 'read-only'
