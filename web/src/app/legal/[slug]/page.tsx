import Link from 'next/link';
import fs from 'fs';
import path from 'path';

import { renderMarkdown } from '@/lib/legal-markdown';

interface LegalPageProps {
  params: Promise<{ slug: string }>;
}

const TITLES: Record<string, string> = {
  terms: 'Terms of Service',
  privacy: 'Privacy Policy',
};

function getContent(slug: string): string | null {
  const allowed = ['terms', 'privacy'];
  if (!allowed.includes(slug)) return null;

  const filePath = path.join(process.cwd(), 'public', 'legal', `${slug}.md`);
  try {
    return fs.readFileSync(filePath, 'utf-8');
  } catch {
    return null;
  }
}

export default async function LegalPage({ params }: LegalPageProps) {
  const { slug } = await params;
  const content = getContent(slug);
  const title = TITLES[slug] || slug;

  if (!content) {
    return (
      <div className="min-h-screen bg-[#060912] text-white p-6 md:p-12 max-w-4xl mx-auto">
        <h1 className="text-3xl font-black">Page not found</h1>
        <Link href="/signup" className="text-indigo-400 hover:text-indigo-300 underline mt-4 block">
          Back to sign up
        </Link>
      </div>
    );
  }

  const rendered = renderMarkdown(content);

  return (
    <div className="min-h-screen bg-[#060912] text-white p-6 md:p-12 max-w-4xl mx-auto">
      <Link
        href="/signup"
        className="inline-flex items-center gap-2 text-sm text-white/40 hover:text-white/60 transition-colors mb-8"
      >
        <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m15 18-6-6 6-6"/></svg>
        Back
      </Link>

      <div
        className="[&_h1]:text-white [&_h2]:text-white [&_strong]:text-white/90 [&_a]:text-indigo-400 [&_p]:text-sm [&_p]:text-white/70 [&_p]:leading-relaxed [&_p]:my-3 [&_li]:text-white/70 [&_ul]:list-disc [&_ul]:pl-5 [&_ul]:space-y-2 [&_ul]:my-3"
        dangerouslySetInnerHTML={{ __html: rendered }}
      />
    </div>
  );
}
