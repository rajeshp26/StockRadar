/**
 * WEB-010: minimal Markdown renderer for local, allowlisted legal documents.
 *
 * Everything interpolated into HTML is escaped. Link targets are additionally
 * restricted to an http/https/mailto allowlist so a `javascript:` URL cannot
 * become an executable anchor if the source ever becomes lower-trust.
 */

const SAFE_LINK = /^(https?:\/\/|mailto:)/i;

export function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function renderMarkdown(md: string): string {
  const lines = md.split("\n");
  let html = "";
  let inList = false;

  for (const line of lines) {
    if (line.startsWith("# ")) {
      html += `<h1 class="text-3xl font-black mb-2">${escapeHtml(line.slice(2))}</h1>`;
    } else if (line.startsWith("## ")) {
      html += `<h2 class="text-lg font-bold text-white mt-8 mb-3">${escapeHtml(line.slice(3))}</h2>`;
    } else if (line.startsWith("- **") && line.includes("**:")) {
      const colonIdx = line.indexOf("**:");
      const bold = escapeHtml(line.slice(3, colonIdx));
      const rest = escapeHtml(line.slice(colonIdx + 3));
      html += `<li class="ml-5 list-disc text-white/70"><strong>${bold}:</strong>${rest}</li>`;
      inList = true;
    } else if (line.startsWith("- ")) {
      if (!inList) { html += '<ul class="list-disc pl-5 space-y-2 my-3">'; inList = true; }
      html += `<li class="text-white/70">${escapeHtml(line.slice(2))}</li>`;
    } else if (line.trim() === "" && inList) {
      html += "</ul>";
      inList = false;
    } else if (line.startsWith("**") && line.endsWith("**")) {
      html += `<p class="text-sm text-white/70 leading-relaxed my-3"><strong>${escapeHtml(line.slice(2, -2))}</strong></p>`;
    } else if (line.trim()) {
      if (inList) { html += "</ul>"; inList = false; }
      const processed = escapeHtml(line)
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/\[(.+?)\]\((.+?)\)/g, (match, label: string, url: string) =>
          SAFE_LINK.test(url)
            ? `<a href="${url}" class="text-indigo-400 hover:text-indigo-300 underline">${label}</a>`
            : `${label} (${url})`,
        );
      html += `<p class="text-sm text-white/70 leading-relaxed my-3">${processed}</p>`;
    }
  }

  if (inList) html += "</ul>";
  return html;
}
