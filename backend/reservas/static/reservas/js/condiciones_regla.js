// Mantiene los selectores de preferencia en filas existentes y nuevas de Admin.
(() => {
  function actualizar(metrica, conservar) {
    const fila = metrica.closest('.form-row');
    if (!fila) return;
    const actual = fila.querySelector('[name$="-valor"]');
    const operador = fila.querySelector('[name$="-operador"]');
    if (!actual || !operador) return;
    const preferencias = JSON.parse(metrica.dataset.preferencias || '{}');
    const opciones = preferencias[metrica.value];
    const valor = conservar ? actual.value : '';
    const ayuda = actual.closest('td')?.querySelector('.help');
    if (ayuda) ayuda.textContent = opciones
      ? 'Selecciona una opción y agrega otra condición con el mínimo de encuentros en esa preferencia.'
      : 'Cantidades: 3. Notas: 4.5. Porcentajes: 60 (sin %).';
    if (opciones) {
      const selector = document.createElement('select');
      selector.name = actual.name;
      selector.id = actual.id;
      selector.required = actual.required;
      selector.dataset.preferencia = '1';
      selector.add(new Option('Selecciona una opción', ''));
      for (const [codigo, nombre] of opciones) selector.add(new Option(nombre, codigo));
      selector.value = valor;
      actual.replaceWith(selector);
      for (const opcion of operador.options) opcion.disabled = opcion.value !== 'EQ';
      operador.value = 'EQ';
    } else {
      for (const opcion of operador.options) opcion.disabled = false;
      // El servidor pudo renderizar solo igualdad para la preferencia anterior.
      if (!Array.from(operador.options).some(o => o.value === 'GTE')) {
        operador.add(new Option('Como mínimo (≥)', 'GTE'));
        operador.add(new Option('Como máximo (≤)', 'LTE'));
      }
      if (actual.dataset.preferencia) {
        const entrada = document.createElement('input');
        entrada.type = 'text';
        entrada.name = actual.name;
        entrada.id = actual.id;
        entrada.required = actual.required;
        entrada.value = valor;
        actual.replaceWith(entrada);
      }
    }
  }
  function preparar(contenedor) {
    contenedor.querySelectorAll('select[data-preferencias]').forEach(metrica => actualizar(metrica, true));
  }
  document.addEventListener('DOMContentLoaded', () => preparar(document));
  document.addEventListener('change', evento => {
    if (evento.target.matches('select[data-preferencias]')) actualizar(evento.target, false);
  });
  document.addEventListener('formset:added', evento => preparar(evento.target));
})();
