import { defineCollection, z } from 'astro:content';
import { glob } from 'astro/loaders';

const ansiklopedi = defineCollection({
  loader: glob({ pattern: '**/*.md', base: './src/content/ansiklopedi' }),
  schema: z.object({
    order: z.number(),
    slug: z.string(),
    title: z.string(),
    subtitle: z.string(),
    period: z.string(),
    summary: z.string(),
    keywords: z.array(z.string()),
    sources: z.array(
      z.object({
        bookSlug: z.string(),
        bookTitle: z.string(),
        author: z.string(),
        chapterSlug: z.string().optional(),
        note: z.string(),
      })
    ),
    relatedArticles: z.array(z.string()),
  }),
});

export const collections = { ansiklopedi };
