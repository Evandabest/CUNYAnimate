/**
 * CA-714: reads a Brightspace course title the way CUNY writes it, for example
 * "2026 FA [1] CSC 30400 D [19247] Intro to Theoretical Comp Sci [Lecture] [City College]",
 * into the parts the Schedule of Classes shows. Titles in other shapes keep their full text as the name.
 */
export interface CourseName {
  name: string;
  code?: string;
  section?: string;
  term?: string;
  campus?: string;
  component?: string;
}

const TERMS: Record<string, string> = { FA: 'Fall', SP: 'Spring', SU: 'Summer', WI: 'Winter' };
const COMPONENTS = new Set(['Lecture', 'Lab', 'Laboratory', 'Recitation', 'Seminar', 'Discussion', 'Independent Study', 'Studio']);

export function parseCourseName(title: string): CourseName {
  let rest = ` ${title.replace(/\s+/g, ' ').trim()} `;
  const result: Omit<CourseName, 'name'> = {};

  const term = /^ (\d{4}) (FA|SP|SU|WI) /.exec(rest);
  if (term) {
    result.term = `${TERMS[term[2]]} ${term[1]}`;
    rest = ` ${rest.slice(term[0].length)}`;
  }
  const brackets = [...rest.matchAll(/\[([^\]]*)\]/g)].map(match => match[1].trim());
  rest = rest.replace(/\[[^\]]*\]/g, ' ');
  for (const part of brackets) {
    if (/^\d+$/.test(part)) continue; // session marker or class number
    if (COMPONENTS.has(part)) result.component = part;
    else if (/college|school|center|cuny/i.test(part)) result.campus = part;
  }
  const code = / ([A-Z]{2,5}) (\d{4,5}[A-Z]?)(?: ([A-Z0-9]{1,4}))? /.exec(rest);
  if (code) {
    result.code = `${code[1]} ${code[2]}`;
    if (code[3]) result.section = code[3];
    rest = `${rest.slice(0, code.index)} ${rest.slice(code.index + code[0].length)}`;
  }
  const name = rest.replace(/\s+/g, ' ').trim();
  return { ...result, name: name || title.trim() };
}

/** "CSC 30400 · Intro to Theoretical Comp Sci", or the name alone. */
export function shortCourseName(title: string) {
  const parsed = parseCourseName(title);
  return parsed.code ? `${parsed.code} · ${parsed.name}` : parsed.name;
}

/** "Fall 2026 · Section D · City College" from whichever parts are known. */
export function courseDetails(parsed: CourseName) {
  return [parsed.term, parsed.section && `Section ${parsed.section}`, parsed.campus].filter(Boolean).join(' · ');
}
