import { defineConfig } from 'astro/config';

const rawBase = process.env.SITE_BASE || '/';
const normalizedBase =
  rawBase === '/' ? '/' : `/${rawBase.replace(/^\/+|\/+$/g, '')}/`;

function rehypePrefixBase() {
  return (tree) => {
    if (normalizedBase === '/') return;
    const prefix = normalizedBase.replace(/\/$/, '');
    const visit = (node) => {
      if (!node || typeof node !== 'object') return;
      if (node.type === 'element' && node.properties) {
        for (const prop of ['href', 'src']) {
          const val = node.properties[prop];
          if (
            typeof val === 'string' &&
            val.startsWith('/') &&
            !val.startsWith('//') &&
            val !== prefix &&
            !val.startsWith(`${prefix}/`)
          ) {
            node.properties[prop] = `${prefix}${val}`;
          }
        }
      } else if (node.type === 'raw' && typeof node.value === 'string') {
        node.value = node.value.replace(
          /\b(href|src)=("|')(\/(?!\/)[^"']*)\2/g,
          (match, attr, quote, url) =>
            url === prefix || url.startsWith(`${prefix}/`)
              ? match
              : `${attr}=${quote}${prefix}${url}${quote}`
        );
      }
      if (Array.isArray(node.children)) {
        for (const child of node.children) visit(child);
      }
    };
    visit(tree);
  };
}

export default defineConfig({
  output: 'static',
  site: process.env.SITE_URL || undefined,
  base: normalizedBase,
  compressHTML: true,
  markdown: {
    rehypePlugins: [rehypePrefixBase],
  },
  build: {
    format: 'directory',
  },
});
