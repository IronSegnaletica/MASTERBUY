// Password casuale di 14 caratteri in due gruppi, senza lettere che si confondono (0/O, 1/l/I).
(() => {
  const bottone = document.getElementById("genera");
  if (!bottone) return;
  const ALFABETO = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789";
  const casuale = () => {
    const limite = 256 - (256 % ALFABETO.length); // scarta l'eccesso: ogni lettera ha la stessa probabilità
    let s = "";
    while (s.length < 14) {
      const [n] = crypto.getRandomValues(new Uint8Array(1));
      if (n < limite) s += ALFABETO[n % ALFABETO.length];
    }
    return s.slice(0, 7) + "-" + s.slice(7);
  };
  const riquadro = document.getElementById("generata");
  const campi = ["password", "ripeti"].map((id) => document.getElementById(id));
  bottone.addEventListener("click", () => {
    const p = casuale();
    campi.forEach((c) => { c.value = p; });
    riquadro.querySelector("b").textContent = p;
    riquadro.hidden = false;
    document.getElementById("da_cambiare").checked = true;
  });
  // Se poi si scrive a mano, quella mostrata non vale più.
  campi.forEach((c) => c.addEventListener("input", () => { riquadro.hidden = true; }));
})();
