const install = document.querySelector(".install");
const button = install.querySelector("button");
const status = install.querySelector("[role=status]");
let timer;
const say = (label, spoken) => {
  button.textContent = label;
  status.textContent = spoken;
};
button.hidden = false;
button.addEventListener("click", async () => {
  const chosen = install.querySelector(":checked").value;
  const code = install.querySelector(`[data-for="${chosen}"]`);
  clearTimeout(timer);
  try {
    await navigator.clipboard.writeText(code.textContent);
    say("Copied", `Copied ${code.textContent}`);
  } catch {
    getSelection().selectAllChildren(code);
    say("Selected", "Couldn’t copy. The command is selected.");
  }
  timer = setTimeout(say, 2000, "Copy", "");
});
install.addEventListener("change", () => {
  clearTimeout(timer);
  say("Copy", "");
});
