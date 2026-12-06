(() => {
  const campo = document.querySelector("#pergunta");
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
  setter.call(campo, "Trabalho 8 horas por dia e tenho 2 horas livres à noite. Como encaixo o estudo?");
  campo.dispatchEvent(new Event("input", { bubbles: true }));
  campo.closest("form").requestSubmit();
})();
