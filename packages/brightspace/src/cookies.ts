/** Tenant cookie handling shared by the Electron session (kept free of Electron imports for tests). */

export type TenantCookie = { name: string; value: string; path: string; expires: number | null };

export function validCookie(cookie: Partial<TenantCookie> | null): cookie is TenantCookie {
  return !!cookie && typeof cookie.name === 'string' && /^[!#$%&'*+.^_`|~\w-]+$/.test(cookie.name)
    && typeof cookie.value === 'string' && /^[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]*$/.test(cookie.value)
    && typeof cookie.path === 'string' && cookie.path.startsWith('/')
    && (cookie.expires === null || Number.isFinite(cookie.expires));
}

/** Apply rotated tenant cookies (CA-705). Returns the new list, or null when nothing changed. */
export function mergeSetCookies(cookies: TenantCookie[], headers: string[], hostname: string, now = Date.now()): TenantCookie[] | null {
  let next = cookies;
  for (const header of headers) {
    const [pair, ...attributes] = header.split(';').map(part => part.trim());
    const split = pair.indexOf('=');
    if (split < 1) continue;
    const cookie: TenantCookie = { name: pair.slice(0, split), value: pair.slice(split + 1), path: '/', expires: null };
    let removed = false;
    let foreign = false;
    for (const attribute of attributes) {
      const [key, ...rest] = attribute.split('=');
      const value = rest.join('=');
      switch (key.toLowerCase()) {
        case 'path': if (value.startsWith('/')) cookie.path = value; break;
        case 'domain': if (value.replace(/^\./, '').toLowerCase() !== hostname) foreign = true; break;
        case 'max-age': {
          const seconds = Number(value);
          if (Number.isFinite(seconds)) {
            if (seconds <= 0) removed = true;
            else cookie.expires = now / 1000 + seconds;
          }
          break;
        }
        case 'expires': {
          const at = Date.parse(value);
          if (!Number.isNaN(at) && cookie.expires === null) {
            if (at <= now) removed = true;
            else cookie.expires = at / 1000;
          }
          break;
        }
      }
    }
    if (foreign || !validCookie(cookie)) continue;
    const others = next.filter(old => !(old.name === cookie.name && old.path === cookie.path));
    const same = next.find(old => old.name === cookie.name && old.path === cookie.path);
    if (removed) {
      if (same) next = others;
    } else if (!same || same.value !== cookie.value || same.expires !== cookie.expires) {
      next = [...others, cookie];
    }
  }
  return next === cookies ? null : next;
}

