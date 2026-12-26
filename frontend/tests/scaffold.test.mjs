import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

test('frontend API client never calls Plex directly', () => {
  const clientSource = readFileSync(new URL('../src/api/client.ts', import.meta.url), 'utf8');
  assert.doesNotMatch(clientSource, /32400|plex\.tv|X-Plex-Token/i);
  assert.match(clientSource, /\/api\/health/);
  assert.match(clientSource, /\/api\/movies/);
  assert.match(clientSource, /\/api\/sync\?mock=true/);
});
