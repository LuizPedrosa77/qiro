(function () {
  var saved = localStorage.getItem('qiro-theme') || localStorage.getItem('qiro-client-theme');
  var theme = saved === 'black' || saved === 'dark' ? 'black' : 'light';
  document.documentElement.dataset.theme = theme;

  function updateButtons() {
    document.querySelectorAll('[data-theme-toggle]').forEach(function (button) {
      var isBlack = document.documentElement.dataset.theme === 'black';
      button.setAttribute('aria-label', isBlack ? 'Ativar tema claro' : 'Ativar tema black');
      button.setAttribute('title', isBlack ? 'Ativar tema claro' : 'Ativar tema black');
      button.setAttribute('aria-pressed', String(isBlack));
      var label = button.querySelector('[data-theme-label]');
      if (label) label.textContent = isBlack ? 'Light' : 'Black';
    });
  }

  window.qiroSetTheme = function (next) {
    var theme = next === 'black' ? 'black' : 'light';
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('qiro-theme', theme);
    localStorage.setItem('qiro-client-theme', theme);
    updateButtons();
  };

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-theme-toggle]').forEach(function (button) {
      button.addEventListener('click', function () {
        qiroSetTheme(document.documentElement.dataset.theme === 'black' ? 'light' : 'black');
      });
    });
    updateButtons();
  });
}());
