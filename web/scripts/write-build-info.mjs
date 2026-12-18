import { writeFile } from 'node:fs/promises';

const generatedFile = new URL('../src/app/build-info.generated.ts', import.meta.url);
const timestamp = new Date().toISOString();

await writeFile(generatedFile, `export const APP_BUILD_TIMESTAMP = ${JSON.stringify(timestamp)};\n`);
