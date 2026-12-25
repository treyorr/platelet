import DefaultTheme from "vitepress/theme-without-fonts";
import { h } from "vue";
import CopyPage from "./CopyPage.vue";
import "./style.css";

export default {
  extends: DefaultTheme,
  Layout: () => h(DefaultTheme.Layout, null, {
    "nav-bar-title-before": () => h("img", { class: "mark", src: "/favicon.svg", alt: "", width: 24, height: 24 }),
    "doc-before": () => h(CopyPage),
  }),
};
