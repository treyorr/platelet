// Colours a piece of Python at build time: just enough of the language for the example.
export const escape = (text) => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");

const KEYWORDS = new Set("and as assert async await break class continue def del elif else except finally for from global if import in is lambda not or pass raise return try while with yield".split(" "));
const TOKEN = /(?<value>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b\d[\d_]*(?:\.\d+)?\b|\b(?:True|False|None)\b)|(?<comment>#.*)|(?<name>[A-Za-z_]\w*)|(?<space>\s+)|(?<sign>[^\s\w"'#]+)/y;

/** Names stay bare, in the colour of the text. Strings, numbers and constants go into <i>; keywords, comments and signs into <s>. */
export function highlight(code) {
  let html = "", at = 0;
  while (at < code.length) {
    TOKEN.lastIndex = at;
    const found = TOKEN.exec(code);
    if (!found) throw new Error(`highlight: can't read ${JSON.stringify(code.slice(at, at + 20))}`);
    const { value, name, space } = found.groups, text = escape(found[0]);
    html += value ? `<i>${text}</i>` : space || (name && !KEYWORDS.has(name)) ? text : `<s>${text}</s>`;
    at = TOKEN.lastIndex;
  }
  return html.replaceAll(/<\/s>( *)<s>/g, "$1");
}
