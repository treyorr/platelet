// The colours of code: ink, with platelet's red for what is written out, and greys for the rest.
export default {
  name: "platelet", type: "light",
  colors: { "editor.background": "#fcfbfb", "editor.foreground": "#1d1818" },
  settings: [
    { settings: { foreground: "#1d1818" } },
    { scope: ["string", "constant.numeric", "constant.language", "constant.other"], settings: { foreground: "#b40f28" } },
    { scope: ["string.unquoted"], settings: { foreground: "#1d1818" } },
    { scope: ["keyword", "storage", "keyword.operator"], settings: { foreground: "#6f6464" } },
    { scope: ["comment", "punctuation.definition.comment"], settings: { foreground: "#766c6c" } },
  ],
};
