import { mkdirSync, copyFileSync } from "node:fs";
import { basename } from "node:path";

const target = "public/assets/ocr";
mkdirSync(target, { recursive: true });
for (const source of [
  "tesseract.js/dist/worker.min.js",
  "tesseract.js-core/tesseract-core-lstm.wasm.js",
  "@tesseract.js-data/eng/4.0.0_best_int/eng.traineddata.gz",
]) {
  copyFileSync("node_modules/" + source, target + "/" + basename(source));
}
