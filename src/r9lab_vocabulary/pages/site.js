// The label language switch: shows each concept's label in the chosen language and keeps the
// choice across pages. Without this script the pages show English labels and every language
// in each concept's label table.
const key = "r9lab-label-language";
const pick = document.getElementById("lang");
const show = (lang) => {
  for (const span of document.querySelectorAll(".l")) span.hidden = span.dataset.l !== lang;
};
if (pick) {
  pick.closest(".langs").hidden = false;
  let saved = null;
  try {
    saved = localStorage.getItem(key);
  } catch {}
  if (saved && [...pick.options].some((o) => o.value === saved)) {
    pick.value = saved;
    show(saved);
  }
  pick.addEventListener("change", () => {
    show(pick.value);
    try {
      localStorage.setItem(key, pick.value);
    } catch {}
  });
}
