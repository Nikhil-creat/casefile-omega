// Subtle 3D tilt on cards for fine pointers only.
if (matchMedia("(pointer: fine) and (prefers-reduced-motion: no-preference)").matches) {
  for (const card of document.querySelectorAll(".tilt")) {
    card.addEventListener("pointermove", (e) => {
      const r = card.getBoundingClientRect();
      card.style.transform = `perspective(700px) rotateX(${((e.clientY - r.top) / r.height - .5) * -7}deg) rotateY(${((e.clientX - r.left) / r.width - .5) * 7}deg)`;
    });
    card.addEventListener("pointerleave", () => { card.style.transform = ""; });
  }
}
