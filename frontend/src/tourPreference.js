// Keep the existing key so people who have already seen the guide are not interrupted.
const keyFor = (user) => `ami-guided-tour-v1:${user.user_id}:${user.role}`;
const fallbackSeen = new Set();

export function shouldOpenTour(user) {
  const key = keyFor(user);
  try {
    return localStorage.getItem(key) !== "seen" && !fallbackSeen.has(key);
  } catch {
    return !fallbackSeen.has(key);
  }
}

export function markTourSeen(user) {
  const key = keyFor(user);
  try {
    localStorage.setItem(key, "seen");
    fallbackSeen.delete(key);
  } catch {
    // If browser storage is unavailable, remember within this page lifetime.
    fallbackSeen.add(key);
  }
}
