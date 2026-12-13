/**
 * Prefix internal site paths with Astro's configured BASE_URL.
 * Leaves external URLs, protocol-relative URLs, mailto links, and hash fragments untouched.
 */
export function withBase(path: string): string {
  const rawBase = import.meta.env.BASE_URL || '/';
  const base = rawBase.endsWith('/') ? rawBase.slice(0, -1) : rawBase;

  if (!path) {
    return base ? `${base}/` : '/';
  }

  if (
    /^(https?:)?\/\//i.test(path) ||
    path.startsWith('mailto:') ||
    path.startsWith('tel:') ||
    path.startsWith('#')
  ) {
    return path;
  }

  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${base}${normalizedPath}` || '/';
}

/**
 * Normalize a pathname by stripping BASE_URL and trailing slash (except root '/')
 * so active navigation comparisons work regardless of SITE_BASE.
 */
export function normalizeRoutePath(pathname: string): string {
  const rawBase = import.meta.env.BASE_URL || '/';
  const base = rawBase.endsWith('/') ? rawBase.slice(0, -1) : rawBase;
  let route = pathname;
  if (base && route.startsWith(base)) {
    route = route.slice(base.length) || '/';
  }
  if (route.length > 1 && route.endsWith('/')) {
    route = route.slice(0, -1);
  }
  return route || '/';
}

/**
 * Determine whether a navigation href corresponds to the current route.
 */
export function isActiveNav(currentPathname: string, targetPath: string): boolean {
  const current = normalizeRoutePath(currentPathname);
  const target = normalizeRoutePath(targetPath);
  if (target === '/') {
    return current === '/';
  }
  return current === target || current.startsWith(`${target}/`);
}
