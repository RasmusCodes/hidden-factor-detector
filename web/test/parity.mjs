// JS engine vs Python engine on the same (quantised) bundle data.  Run: node web/test/parity.mjs
// (without Node: serve web/ over http and open test/parity.html)
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import * as E from "../engine.js";
import { BUNDLE } from "../data/bundle.js";
import { runParity } from "./parity_core.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const G = JSON.parse(readFileSync(join(here, "golden.json"), "utf8"));
const { checks, fails } = runParity(E, BUNDLE, G);
console.log(`${checks - fails} of ${checks} checks match`);
if (fails) process.exit(1);
