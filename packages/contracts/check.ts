// Validates the shared v1 fixtures against the v1 schemas (same expectations as the Python checker).
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";

const root = dirname(fileURLToPath(import.meta.url));
const schemaDir = join(root, "schemas", "v1");
const fixtureDir = join(root, "fixtures", "v1");
const readJson = (p: string) => JSON.parse(readFileSync(p, "utf-8"));

const ajv = new Ajv2020({ strict: true, allErrors: true });
(addFormats as unknown as (a: unknown) => void)(ajv);

const schemaIds = new Map<string, string>();
for (const f of readdirSync(schemaDir).filter((n) => n.endsWith(".schema.json")).sort()) {
  const schema = readJson(join(schemaDir, f));
  ajv.addSchema(schema);
  schemaIds.set(f.replace(".schema.json", ""), schema.$id);
}

const index = readJson(join(fixtureDir, "index.json")) as {
  fixtures: { file: string; schema: string; expected: "valid" | "invalid" }[];
};

let failures = 0;
const listed = new Set(index.fixtures.map((e) => e.file));
for (const kind of ["valid", "invalid"]) {
  for (const f of readdirSync(join(fixtureDir, kind)).filter((n) => n.endsWith(".json"))) {
    if (!listed.has(`${kind}/${f}`)) {
      console.error(`FAIL unlisted fixture ${kind}/${f}`);
      failures++;
    }
  }
}
for (const entry of index.fixtures) {
  const id = schemaIds.get(entry.schema);
  const validate = id ? ajv.getSchema(id) : undefined;
  if (!validate) {
    console.error(`FAIL ${entry.file}: unknown schema ${entry.schema}`);
    failures++;
    continue;
  }
  const ok = validate(readJson(join(fixtureDir, entry.file)));
  const want = entry.expected === "valid";
  if (ok !== want) {
    console.error(`FAIL ${entry.file}: expected ${entry.expected}, got ${ok ? "valid" : "invalid"}`);
    failures++;
  } else {
    console.log(`ok   ${entry.file} (${entry.expected})`);
  }
}
console.log(`${index.fixtures.length} fixtures checked, ${failures} failure(s)`);
process.exit(failures ? 1 : 0);
