import assert from 'node:assert/strict';
import { test } from 'node:test';
import { courseDetails, parseCourseName, shortCourseName } from '../src/shared/course-name.ts';

test('CUNY course titles split into code, name, term, section and campus (CA-714)', () => {
  assert.deepEqual(parseCourseName('2026 FA [1] CSC 30400 D [19247] Intro to Theoretical Comp Sci [Lecture] [City College]'), {
    term: 'Fall 2026', component: 'Lecture', campus: 'City College', code: 'CSC 30400', section: 'D', name: 'Intro to Theoretical Comp Sci',
  });
  // The code can follow the name.
  assert.deepEqual(parseCourseName('2025 SP [1] Fundamentals Computer Systems CSC 21100 CC1 [35261] [Lecture] [City College]'), {
    term: 'Spring 2025', component: 'Lecture', campus: 'City College', code: 'CSC 21100', section: 'CC1', name: 'Fundamentals Computer Systems',
  });
  const math = parseCourseName('2026 SP [1] MATH 34600 H [34092] Elements of Linear Algebra [Lecture] [City College]');
  assert.equal(shortCourseName('2026 SP [1] MATH 34600 H [34092] Elements of Linear Algebra [Lecture] [City College]'), 'MATH 34600 · Elements of Linear Algebra');
  assert.equal(courseDetails(math), 'Spring 2026 · Section H · City College');
});

test('other titles keep their text (CA-714)', () => {
  assert.deepEqual(parseCourseName('Data Structures'), { name: 'Data Structures' });
  assert.deepEqual(parseCourseName('City College Student Resources [City College]'), { campus: 'City College', name: 'City College Student Resources' });
  assert.equal(parseCourseName('[123]').name, '[123]');
});
