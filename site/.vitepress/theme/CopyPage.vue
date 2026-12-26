<script setup>
import { useData } from "vitepress";
import { ref, watch } from "vue";

const { frontmatter } = useData();
const LABELS = { "": "Copy as Markdown", copied: "Copied", failed: "Couldn’t copy" };
const state = ref("");
let timer;
watch(() => frontmatter.value.markdown, () => { state.value = ""; });

async function copy() {
  clearTimeout(timer);
  const text = fetch(frontmatter.value.markdown).then((answer) => {
    if (!answer.ok) throw new Error(`${answer.status}`);
    return answer.text();
  });
  try {
    // Safari wants the clipboard asked for within the click, so it gets a promise of the text.
    if (navigator.clipboard.write && window.ClipboardItem) {
      await navigator.clipboard.write([new ClipboardItem({ "text/plain": text.then((all) => new Blob([all], { type: "text/plain" })) })]);
    } else await navigator.clipboard.writeText(await text);
    state.value = "copied";
  } catch {
    state.value = "failed";
  }
  timer = setTimeout(() => { state.value = ""; }, 2400);
}
</script>

<template>
  <div v-if="frontmatter.markdown" class="copy-page">
    <button type="button" :class="state" @click="copy"><span aria-hidden="true" class="sheets" />{{ LABELS[state] }}</button>
    <a :href="frontmatter.markdown" target="_self">View as Markdown</a>
    <span class="visually-hidden" role="status">{{ state && LABELS[state] }}</span>
  </div>
</template>
