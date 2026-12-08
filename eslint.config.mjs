import js from "@eslint/js";
import globals from "globals";
import { existsSync } from "node:fs";

export default [
  js.configs.recommended,
  {
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "script",
      globals: {
        ...globals.browser,
        // Loaded via <script src> in templates
        marked: "readonly",
        Sortable: "readonly",
        openCardDialog: "readonly",
      },
    },
    rules: {
      "no-unused-vars": ["warn", { argsIgnorePattern: "^_", caughtErrorsIgnorePattern: "^_" }],
      "no-undef": "error",
      "no-console": "off",
      "no-redeclare": "error",
      "no-empty": ["error", { "allowEmptyCatch": true }],
      // Per-function size cap (counts real code, not blanks/comments). Keeps any
      // single function readable; the pre-commit hook runs this on staged web/*.js
      // (a ratchet — only files a commit touches).
      "max-lines-per-function": ["error", { max: 100, skipBlankLines: true, skipComments: true }],
      // Line length: a warning here (it shows the limit in an editor and in the
      // hook output). The gate is ~/bin/line-length-check in scripts/pre-commit,
      // which blocks on the lines a commit ADDS, so old long lines pass until touched.
      "max-len": ["warn", { code: 100, ignoreUrls: true }],
    },
  },
  {
    // web/*.js are same-global-scope files loaded in order (not modules), so each
    // file references globals defined in its siblings. Linted in isolation that
    // reads as undefined/unused — disable those two here; the size cap still runs.
    // apps/*/web is the same thing inside an app submodule (apps/README.md); the
    // hook runs eslint from the submodule, which finds this config walking up.
    files: ["web/**/*.js", "apps/*/web/**/*.js"],
    rules: {
      "no-undef": "off",
      "no-unused-vars": "off",
    },
  },
  // spire is held out of the line-length gate until its checkout carries a root
  // .line-length (scripts/pre-commit says why), so its warnings would only be
  // noise. Remove this block with that case once the file has shipped.
  ...(existsSync(new URL("apps/spire/.line-length", import.meta.url)) ? [] : [{
    files: ["apps/spire/**"],
    rules: {
      "max-len": "off",
    },
  }]),
];
