// Biome has no option to fail on findings of level "info", so read its summary.
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';

const biome = createRequire(import.meta.url).resolve('@biomejs/biome/bin/biome');
const result = spawnSync(process.execPath, [biome, 'lint', '--error-on-warnings'], {
  encoding: 'utf8',
});
process.stdout.write(result.stdout);
process.stderr.write(result.stderr);
const infos = /^Found \d+ infos?\.$/m.test(result.stdout + result.stderr);
process.exit(result.status !== 0 || infos ? 1 : 0);
